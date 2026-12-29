#!/usr/bin/env python3
"""Exporter for ``ark-battle/state/theme_packs/_common_functional/``.

Builds a 100% authentic, ZERO-hand-drawn, ZERO-synthetic common functional tiles & traps
catalog used by ``CustomMapBuilder.enable_functional_tile_fallbacks(...)``:
  - **ZERO PIL / ZERO ImageDraw / ZERO procedural textures**: Every single ``.arkm`` mesh
    and ``.png`` PBR texture under ``_common_functional/`` is extracted VERBATIM from
    official PC 2.8.01 Arknights client ``.ab`` bundles (either hardlinked from already-
    exported Theme Packs or extracted directly via ``scene_importer.import_vanilla_scene``
    from official donor stage ``.ab`` bundles), with exact ``source_ab`` provenance
    recorded in ``functional_catalog.json``.
  - **Flat Floor-Rune Overlays** (`visual_kind="flat_decal"`, 6 tileKeys, 100% same-origin &
    coordinate-grounded per #218): verbatim official ``Mesh/S_patch/*`` / ``S_common_nopass/*``
    quads mounted via ``TileStyleRule.overlay_mesh`` (`keep_theme_base_tile=True`):
    `tile_healing` (`main_02-10` `S_patch_9`), `tile_defup` (`main_03-08`
    `S_common_nopass_035`), `tile_defbreak` (`act13side_09` `S_patch76`),
    `tile_bigforce` (`act13d5_ex04` `S_common_nopass_11`), `tile_gazebo` (`main_02-08`
    `S_patch_22`), `tile_speedup` (`act3autochess_m12_sub_01` `S_patch4_3`).
  - **B-Class 3D Functional Tile Fallbacks** (`visual_kind="mesh_3d"`, 30 tileKeys, 100%
    same-origin & coordinate-grounded with `source_stage` + `verified_tile_cells`):
    - `tile_volcano` (`main_04-06` `S_playground_fire5`), `tile_telin`/`tile_telout`
      (`act12d0_ex04`), `tile_grass` (`act12d0_ex04` `S_Grass_14_087`), `tile_grvtybtn`
      (`act25side_08`), `tile_hole` (`act31side_08` `S_outworld_groundhole_12`),
    - `tile_icestr` (`act14side_01`), `tile_icetur_{lb,lt,rb,rt}` (`act14side_06` 4 sculpted
      3D corner ramps), `tile_reed`/`tile_reedf`/`tile_reedw` (`act22side_01` `FC-1` tall
      silvery-white 3D `S_Outworld_reeds*` plumes, `flags=3` NO `COLOR0`, `RQ=2450`, `cutout`,
      `_Cull=0`), `tile_quicksand` (`act39side_02` `EP-2` recessed `MT_hamada_background` /
      `Torappu/Scene/StandardFlowSand`, `surface_z_offset=+0.40`, `world_uv=True`),
    - `tile_fence` (`act16side_02` `S_playground_lowg212` + `S_outworld_LowW9`),
      `tile_fence_bound` (`act40side_09`), `tile_stairs`/`tile_passable_wall` (`act23side_08`,
      GAP-4 exact Z aligned), `tile_balloon`/`tile_balloon_fbd` (`act47side_08` `UR-8`),
      `tile_woodrd` (`act26side_02` `S_Outworld_trap_20`, `hide_base_cell=True`),
    - `#14`–`#18`: `tile_magic_circle` (`act18side_ex07`), `tile_magic_circle_h` (`act18side_05`),
      `tile_trench` (`act55side_04` `S_playground_trench_43/79`), `tile_merope`/`tile_rarope`
      (`act33side_04` `S_playground_cableway*`), `tile_ftplant_road` (`act41side_ex01` solid
      `S_playground_Low` + 3D vine `overlay_mesh`), `tile_ftplant_roadf`/`tile_ftplant_wall`
      (`act41side_07` solid `S_playground_Low`/`high` + 3D vine `overlay_mesh`),
    - `#26`–`#27`: `tile_puddle` (`sandbox1_10` 3D oasis basin), `tile_alchemy_road`/`wall`
      (`act52side_08` solid stone + golden `S_patch_high_12` alchemical circle),
      `tile_rabbithole_in_1`/`out_1`/`out_2` (`act53side_08` 3D recessed burrow tunnels).
  - **A-Class Native Effect Tiles** (`visual_kind="native_effect"` / `"flat_decal"` / `"mesh_3d"`, 37):
    including `tile_rcm_operator` (`map_character_01`), `tile_creep`/`tile_creepf`,
    `tile_yinyang_{road,wall,switch}`, `tile_act56side_dream_{road,wall}`, `tile_ftstart`,
    `tile_act27side`, `tile_sleep_{road,wall}`, `tile_bnspck_road`, `tile_toxic*`,
    `tile_mpprts_enemy_born`, `tile_steam`, `tile_pollution_*`, `tile_replace_*`, `tile_act48side`.
  - **D-Class Verified Traps** (121 trap IDs): verified verbatim against live PC 2.8.01
    ``character_table.json``.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import copy
import json
import os
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parents[2]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkstudio.core.runtime_paths import (  # noqa: E402
    default_client_ab_root,
    default_client_data_dir,
    resolve_client_data_file,
)
from theme_adapters.light_extractor import (  # noqa: E402
    _ensure_lz4ak_decoder,
    find_stage_scene_ab,
)
from theme_adapters.official_theme_registry import OFFICIAL_THEMES  # noqa: E402
from theme_adapters.scene_importer import import_vanilla_scene  # noqa: E402

DEFAULT_THEME_PACKS_ROOT = ARK_BATTLE_ROOT / "state" / "theme_packs"
DEFAULT_OUT_DIR = DEFAULT_THEME_PACKS_ROOT / "_common_functional"
AB_WIN_ROOT = default_client_ab_root("Windows")
LIVE_CHAR_TABLE_PATH = (
    resolve_client_data_file("character_table.json") or (default_client_data_dir() / "character_table.json")
)
REF_CHAR_TABLE_PATH = REPO_ROOT / "reference" / "ArknightsGameData" / "zh_CN" / "gamedata" / "excel" / "character_table.json"


def _get_ab_win_root() -> Path:
    return default_client_ab_root("Windows")


def _find_ab_by_prefix(parent_dir: Path, exact_name: str, prefix: str) -> Path | None:
    exact = parent_dir / exact_name
    if exact.is_file():
        return exact
    if parent_dir.is_dir():
        for cand in sorted(parent_dir.iterdir()):
            if cand.is_file() and cand.name.startswith(prefix) and cand.suffix == ".ab":
                return cand
    return None

_TEX_KEYS = ("texture_path", "normal_path", "metallic_path", "emission_path", "dissolve_path")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_ARKM_MAGIC = b"ARKM"


def _hardlink_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        try:
            if src.stat().st_ino == dst.stat().st_ino and src.stat().st_dev == dst.stat().st_dev:
                return
        except OSError:
            pass
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _ab_rel_str(ab_path: Path | None) -> str:
    if ab_path is None:
        return ""
    try:
        return str(ab_path.resolve().relative_to(_get_ab_win_root().resolve())).replace("\\", "/")
    except ValueError:
        return str(ab_path.resolve()).replace("\\", "/")


def _extract_donor_stage_worker(
    stage_id: str,
    ab_path_str: str,
    dst_str: str,
    standalone: bool,
    client_dir_str: str,
) -> tuple[str, bool, str]:
    """Windows spawn-safe top-level worker extracting one official donor stage into staging_dir."""
    if client_dir_str:
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_str
    _ensure_lz4ak_decoder()
    dst = Path(dst_str)
    dst.mkdir(parents=True, exist_ok=True)
    import_vanilla_scene(scene_ab=Path(ab_path_str), out_dir=dst, standalone=standalone)
    return stage_id, standalone, ab_path_str


class _AssetImporter:
    """Imports 100% verbatim official `.arkm` + `.png` files from Theme Packs or official donor `.ab` bundles."""

    def __init__(self, theme_packs_root: Path, out_dir: Path, staging_dir: Path) -> None:
        self.theme_packs_root = theme_packs_root
        self.out_dir = out_dir
        self.staging_dir = staging_dir
        self._brushes_cache: dict[str, dict[str, dict[str, Any]]] = {}
        self._props_cache: dict[str, dict[str, dict[str, Any]]] = {}
        self._donor_dirs: dict[tuple[str, bool], tuple[Path, str]] = {}
        self._donor_palettes: dict[tuple[str, bool], dict[str, dict[str, Any]]] = {}
        self.imported_files: set[str] = set()
        self.file_provenance: dict[str, str] = {}

    def _pack_dir(self, cid: str) -> Path:
        return self.theme_packs_root / cid

    def pack_source_ab(self, cid: str) -> str:
        meta = OFFICIAL_THEMES.get(cid)
        if meta and meta.get("stage_id"):
            ab = find_stage_scene_ab(str(meta["stage_id"]))
            if ab is not None:
                return _ab_rel_str(ab)
        return f"theme_packs/{cid}"

    def prewarm_donors(
        self,
        specs: list[tuple[str, bool, Path | None]],
        *,
        workers: int = 1,
    ) -> None:
        """Extract all independent donor stages in parallel into staging_dir."""
        if workers <= 1 or len(specs) <= 1:
            return
        jobs: list[tuple[str, str, str, bool, str]] = []
        seen: set[tuple[str, bool]] = set()
        client_dir_str = os.environ.get("ARKSTUDIO_CLIENT_DIR", "")
        for stage_id, standalone, ab_override in specs:
            ck = (stage_id, bool(standalone))
            if ck in seen or ck in self._donor_dirs:
                continue
            ab_path = ab_override if ab_override is not None else find_stage_scene_ab(stage_id)
            if ab_path is None or not ab_path.is_file():
                continue
            seen.add(ck)
            suffix = "_standalone" if standalone else ""
            dst = self.staging_dir / f"{stage_id}{suffix}"
            jobs.append((stage_id, str(ab_path.resolve()), str(dst), bool(standalone), client_dir_str))
        if not jobs:
            return
        max_w = min(int(workers), len(jobs))
        with ProcessPoolExecutor(max_workers=max_w) as pool:
            futs = [pool.submit(_extract_donor_stage_worker, *job) for job in jobs]
            for fut in as_completed(futs):
                stage_id, standalone, ab_path_str = fut.result()
                suffix = "_standalone" if standalone else ""
                dst = self.staging_dir / f"{stage_id}{suffix}"
                ab_rel = _ab_rel_str(Path(ab_path_str))
                ck = (stage_id, bool(standalone))
                self._donor_dirs[ck] = (dst, ab_rel)
                pi = json.loads((dst / "palette_index.json").read_text(encoding="utf-8"))
                entries: dict[str, dict[str, Any]] = {}
                for sec, kfield in (("tile_brushes", "brush_id"), ("prop_assets", "prop_id")):
                    for item in pi.get(sec) or []:
                        iid = str(item.get(kfield) or "")
                        if iid:
                            entries[iid] = item
                self._donor_palettes[ck] = entries

    def _ensure_donor_stage(
        self,
        stage_id: str,
        *,
        standalone: bool = False,
        ab_override: Path | None = None,
    ) -> tuple[Path, str]:
        cache_key = (stage_id, bool(standalone))
        if cache_key in self._donor_dirs:
            return self._donor_dirs[cache_key]
        _ensure_lz4ak_decoder()
        ab_path = ab_override if ab_override is not None else find_stage_scene_ab(stage_id)
        if ab_path is None or not ab_path.is_file():
            raise FileNotFoundError(f"Could not locate official scene .ab for donor stage {stage_id!r}")
        suffix = "_standalone" if standalone else ""
        dst = self.staging_dir / f"{stage_id}{suffix}"
        dst.mkdir(parents=True, exist_ok=True)
        import_vanilla_scene(scene_ab=ab_path, out_dir=dst, standalone=standalone)
        ab_rel = _ab_rel_str(ab_path)
        self._donor_dirs[cache_key] = (dst, ab_rel)
        pi = json.loads((dst / "palette_index.json").read_text(encoding="utf-8"))
        entries: dict[str, dict[str, Any]] = {}
        for sec, kfield in (("tile_brushes", "brush_id"), ("prop_assets", "prop_id")):
            for item in pi.get(sec) or []:
                iid = str(item.get(kfield) or "")
                if iid:
                    entries[iid] = item
        self._donor_palettes[cache_key] = entries
        return dst, ab_rel

    # Verified 1:1 asset ID mapping between legacy scene_importer exports and current PBR scene_importer exports
    # (same exact official GameObject & bounding box; only the material hash suffix / brush-vs-prop bucket updated).
    _PACK_ASSET_ALIASES: dict[tuple[str, str], tuple[str, ...]] = {
        ("act25side", "s_outworld_anniu_88c8f83729"): ("s_outworld_anniu_80d0e5d0a9",),
        ("act25side", "s_playground_button_up_7ae9e1b11e"): ("s_playground_button_up_da04e86742",),
        ("act14side", "s_playground_icegird_f7bf7eddd4"): ("s_playground_icegird_fdb55f5990",),
        ("act14side", "s_playground_icegird_0ba1fccb04"): ("s_playground_icegird_fa7547caca",),
        ("act14side", "s_playground_icegird_88d08e8152"): ("s_playground_icegird_35d923b8f4",),
        ("act16side", "s_playground_lowg_e4e2621263"): ("s_playground_lowg_ebcc53aa86",),
        ("act16side", "s_outworld_loww_079f0fe018"): ("s_outworld_loww_c66e6415e8", "s_outworld_loww_8150b13dba"),
        ("act23side", "s_outworld_louti_6976a1791c"): ("s_outworld_louti_314bc4b47d",),
        ("act23side", "s_outworld_louti_95b4948018"): ("s_outworld_louti_e8cde10c80",),
    }

    def _ensure_pack_catalogs(self, cid: str) -> None:
        if cid not in self._brushes_cache:
            arr = json.loads((self._pack_dir(cid) / "catalogs" / "brushes.json").read_text(encoding="utf-8"))
            self._brushes_cache[cid] = {b["brush_id"]: b for b in arr}
        if cid not in self._props_cache:
            arr = json.loads((self._pack_dir(cid) / "catalogs" / "props.json").read_text(encoding="utf-8"))
            self._props_cache[cid] = {p["prop_id"]: p for p in arr}

    def _resolve_pack_asset(self, cid: str, asset_id: str, *, prefer_brush: bool) -> dict[str, Any]:
        self._ensure_pack_catalogs(cid)
        primary = self._brushes_cache[cid] if prefer_brush else self._props_cache[cid]
        secondary = self._props_cache[cid] if prefer_brush else self._brushes_cache[cid]
        for cand in (asset_id, *self._PACK_ASSET_ALIASES.get((cid, asset_id), ())):
            if cand in primary:
                return copy.deepcopy(primary[cand])
            if cand in secondary:
                return copy.deepcopy(secondary[cand])
        raise KeyError(f"Pack asset {asset_id!r} not found in theme_packs/{cid} (brushes or props)")

    def get_brush(self, cid: str, brush_id: str) -> dict[str, Any]:
        return self._resolve_pack_asset(cid, brush_id, prefer_brush=True)

    def get_prop(self, cid: str, prop_id: str) -> dict[str, Any]:
        return self._resolve_pack_asset(cid, prop_id, prefer_brush=False)

    def get_donor_asset(
        self,
        stage_id: str,
        asset_id: str,
        *,
        standalone: bool = False,
        ab_override: Path | None = None,
    ) -> tuple[dict[str, Any], Path, str]:
        d_dir, ab_rel = self._ensure_donor_stage(stage_id, standalone=standalone, ab_override=ab_override)
        pal = self._donor_palettes[(stage_id, bool(standalone))]
        if asset_id not in pal:
            raise KeyError(f"Donor asset {asset_id!r} not found in extracted stage {stage_id!r} (standalone={standalone})")
        return copy.deepcopy(pal[asset_id]), d_dir, ab_rel

    def _copy_asset_file(
        self,
        src_root: Path,
        rel_src: str,
        dst_subdir: str,
        *,
        prefix: str | None = None,
        source_ab: str,
        use_copy: bool = False,
    ) -> str:
        src = src_root / rel_src
        if not src.is_file():
            raise FileNotFoundError(f"Missing official source asset: {src}")
        fname = f"{prefix}_{src.name}" if prefix else src.name
        rel_dst = f"{dst_subdir}/{fname}"
        dst = self.out_dir / rel_dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        if use_copy:
            if dst.exists() or dst.is_symlink():
                dst.unlink()
            shutil.copy2(src, dst)
        else:
            _hardlink_or_copy(src, dst)
        self.imported_files.add(rel_dst)
        self.file_provenance[rel_dst] = source_ab
        return rel_dst

    def import_file(self, cid: str, rel_src: str, dst_subdir: str, prefix: str | None = None) -> str:
        return self._copy_asset_file(
            self._pack_dir(cid),
            rel_src,
            dst_subdir,
            prefix=prefix,
            source_ab=self.pack_source_ab(cid),
            use_copy=False,
        )

    def _import_material_from_root(
        self,
        src_root: Path,
        mat: dict[str, Any],
        *,
        source_ab: str,
        use_copy: bool = False,
        tint_override: list[float] | None = None,
        blend_override: str | None = None,
        render_queue_override: int | None = None,
        alpha_cutoff_override: float | None = None,
        glossiness_override: float | None = None,
        metallic_override: float | None = None,
        float_overrides: dict[str, float] | None = None,
        strip_shader_name: bool = False,
    ) -> dict[str, Any]:
        out = copy.deepcopy(mat)
        for tk in _TEX_KEYS:
            val = out.get(tk)
            if val and isinstance(val, str):
                out[tk] = self._copy_asset_file(
                    src_root,
                    val,
                    "textures",
                    source_ab=source_ab,
                    use_copy=use_copy,
                )
        if strip_shader_name:
            out.pop("shader_name", None)
            out.pop("wave_scale", None)
        if tint_override is not None:
            out["tint"] = [round(float(c), 4) for c in tint_override]
        if blend_override is not None:
            out["blend_mode"] = blend_override
            if blend_override == "opaque":
                out.pop("render_queue", None)
                out.pop("alpha_cutoff", None)
        if render_queue_override is not None:
            out["render_queue"] = int(render_queue_override)
        if alpha_cutoff_override is not None:
            out["alpha_cutoff"] = round(float(alpha_cutoff_override), 4)
        if glossiness_override is not None:
            out["glossiness"] = round(float(glossiness_override), 4)
        if metallic_override is not None:
            out["metallic"] = round(float(metallic_override), 4)
        if float_overrides:
            fo = dict(out.get("float_overrides") or {})
            for fk, fv in float_overrides.items():
                fo[str(fk)] = round(float(fv), 4)
            out["float_overrides"] = fo
        return out

    def import_material(
        self,
        cid: str,
        mat: dict[str, Any],
        *,
        tint_override: list[float] | None = None,
        blend_override: str | None = None,
        render_queue_override: int | None = None,
        alpha_cutoff_override: float | None = None,
    ) -> dict[str, Any]:
        return self._import_material_from_root(
            self._pack_dir(cid),
            mat,
            source_ab=self.pack_source_ab(cid),
            use_copy=False,
            tint_override=tint_override,
            blend_override=blend_override,
            render_queue_override=render_queue_override,
            alpha_cutoff_override=alpha_cutoff_override,
        )

    def import_tile_mesh_from_brush(
        self,
        cid: str,
        brush_id: str,
        *,
        xy_fit: float | None = None,
        z_offset: float = 0.0,
        z_scale: float = 1.0,
        tint_override: list[float] | None = None,
        blend_override: str | None = None,
        render_queue_override: int | None = None,
        cast_shadows: bool | None = None,
    ) -> dict[str, Any]:
        b = self.get_brush(cid, brush_id)
        mesh_rel = self.import_file(cid, b["mesh_path"], "tiles", prefix=cid)
        mat = self.import_material(
            cid,
            b["material"],
            tint_override=tint_override,
            blend_override=blend_override,
            render_queue_override=render_queue_override,
        )
        is_trans = mat.get("blend_mode") == "transparent"
        sz = b.get("size") or [1.0, 1.0, 0.1]
        if xy_fit is None:
            xy_fit = 0.0 if (0.92 <= sz[0] <= 1.08 and 0.92 <= sz[1] <= 1.08) else 1.0
        eff_cast = (not is_trans) if cast_shadows is None else bool(cast_shadows and not is_trans)
        return {
            "mesh_path": mesh_rel,
            "material": mat,
            "xy_fit": round(float(xy_fit), 4),
            "z_scale": round(float(z_scale), 4),
            "z_offset": round(float(z_offset), 4),
            "fit_to_tile_height": False,
            "cast_shadows": eff_cast,
            "keep_base_plateau": not is_trans,
        }

    def import_tile_mesh_from_prop(
        self,
        cid: str,
        prop_id: str,
        *,
        xy_fit: float = 0.98,
        z_offset: float = 0.0,
        z_scale: float = 1.0,
        tint_override: list[float] | None = None,
        blend_override: str | None = None,
        alpha_cutoff_override: float | None = None,
        render_queue_override: int | None = None,
        cast_shadows: bool | None = None,
    ) -> dict[str, Any]:
        p = self.get_prop(cid, prop_id)
        mesh_rel = self.import_file(cid, p["mesh_path"], "tiles", prefix=cid)
        mat = self.import_material(
            cid,
            p["material"],
            tint_override=tint_override,
            blend_override=blend_override,
            alpha_cutoff_override=alpha_cutoff_override,
            render_queue_override=render_queue_override,
        )
        is_trans = mat.get("blend_mode") == "transparent"
        eff_cast = (not is_trans) if cast_shadows is None else bool(cast_shadows and not is_trans)
        return {
            "mesh_path": mesh_rel,
            "material": mat,
            "xy_fit": round(float(xy_fit), 4),
            "z_scale": round(float(z_scale), 4),
            "z_offset": round(float(z_offset), 4),
            "fit_to_tile_height": False,
            "cast_shadows": eff_cast,
            "keep_base_plateau": not is_trans,
        }

    def import_tile_mesh_from_donor(
        self,
        stage_id: str,
        asset_id: str,
        *,
        standalone: bool = False,
        ab_override: Path | None = None,
        xy_fit: float = 0.0,
        z_offset: float = 0.0,
        z_scale: float = 1.0,
        tint_override: list[float] | None = None,
        blend_override: str | None = None,
        alpha_cutoff_override: float | None = None,
        render_queue_override: int | None = None,
        glossiness_override: float | None = None,
        metallic_override: float | None = None,
        float_overrides: dict[str, float] | None = None,
        strip_shader_name: bool = False,
        cast_shadows: bool | None = None,
        keep_base_plateau: bool | None = None,
    ) -> tuple[dict[str, Any], str, str]:
        """Extract a 100% verbatim official 3D tile `.arkm` + PBR textures from a donor stage `.ab`."""
        item, d_dir, ab_rel = self.get_donor_asset(
            stage_id, asset_id, standalone=standalone, ab_override=ab_override
        )
        prefix = stage_id.replace("-", "_")
        mesh_rel = self._copy_asset_file(
            d_dir,
            item["mesh_path"],
            "tiles",
            prefix=prefix,
            source_ab=ab_rel,
            use_copy=True,
        )
        mat = self._import_material_from_root(
            d_dir,
            item["material"],
            source_ab=ab_rel,
            use_copy=True,
            tint_override=tint_override,
            blend_override=blend_override,
            alpha_cutoff_override=alpha_cutoff_override,
            render_queue_override=render_queue_override,
            glossiness_override=glossiness_override,
            metallic_override=metallic_override,
            float_overrides=float_overrides,
            strip_shader_name=strip_shader_name,
        )
        is_trans = mat.get("blend_mode") == "transparent"
        eff_cast = (not is_trans) if cast_shadows is None else bool(cast_shadows and not is_trans)
        eff_plateau = (not is_trans) if keep_base_plateau is None else bool(keep_base_plateau)
        mesh_spec = {
            "mesh_path": mesh_rel,
            "material": mat,
            "xy_fit": round(float(xy_fit), 4),
            "z_scale": round(float(z_scale), 4),
            "z_offset": round(float(z_offset), 4),
            "fit_to_tile_height": False,
            "cast_shadows": eff_cast,
            "keep_base_plateau": eff_plateau,
        }
        return mesh_spec, ab_rel, str(item.get("sample_go") or asset_id)

    def import_overlay_mesh_from_donor(
        self,
        stage_id: str,
        asset_id: str,
        *,
        standalone: bool = False,
        ab_override: Path | None = None,
        xy_fit: float = 0.88,
        z_offset: float = -0.010,
        z_scale: float = 1.0,
        tint_override: list[float] | None = None,
        blend_override: str | None = None,
        alpha_cutoff_override: float | None = None,
        render_queue_override: int | None = None,
        glossiness_override: float | None = None,
        metallic_override: float | None = None,
        float_overrides: dict[str, float] | None = None,
        strip_shader_name: bool = False,
        cast_shadows: bool = False,
    ) -> tuple[dict[str, Any], str, str]:
        """Extract a 100% verbatim official `.arkm` + textures from a donor stage `.ab`."""
        item, d_dir, ab_rel = self.get_donor_asset(
            stage_id, asset_id, standalone=standalone, ab_override=ab_override
        )
        prefix = stage_id.replace("-", "_")
        mesh_rel = self._copy_asset_file(
            d_dir,
            item["mesh_path"],
            "tiles",
            prefix=prefix,
            source_ab=ab_rel,
            use_copy=True,
        )
        mat = self._import_material_from_root(
            d_dir,
            item["material"],
            source_ab=ab_rel,
            use_copy=True,
            tint_override=tint_override,
            blend_override=blend_override,
            alpha_cutoff_override=alpha_cutoff_override,
            render_queue_override=render_queue_override,
            glossiness_override=glossiness_override,
            metallic_override=metallic_override,
            float_overrides=float_overrides,
            strip_shader_name=strip_shader_name,
        )
        is_trans = mat.get("blend_mode") == "transparent"
        mesh_spec = {
            "mesh_path": mesh_rel,
            "material": mat,
            "xy_fit": round(float(xy_fit), 4),
            "z_scale": round(float(z_scale), 4),
            "z_offset": round(float(z_offset), 4),
            "fit_to_tile_height": False,
            "cast_shadows": bool(cast_shadows and not is_trans),
            "keep_base_plateau": False,
        }
        return mesh_spec, ab_rel, str(item.get("sample_go") or asset_id)

    def import_overlay_prop(
        self,
        cid: str,
        prop_id: str,
        *,
        from_brush: bool = False,
        align: str = "base_on_surface",
        fit_xy: float = 0.95,
        blend_override: str | None = None,
        tint_override: list[float] | None = None,
        render_queue_override: int | None = None,
        alpha_cutoff_override: float | None = None,
        cast_shadows: bool | None = None,
    ) -> dict[str, Any]:
        p = self.get_brush(cid, prop_id) if from_brush else self.get_prop(cid, prop_id)
        mesh_rel = self.import_file(cid, p["mesh_path"], "props", prefix=cid)
        mat = self.import_material(
            cid,
            p["material"],
            tint_override=tint_override,
            blend_override=blend_override,
            render_queue_override=render_queue_override,
            alpha_cutoff_override=alpha_cutoff_override,
        )
        is_trans = mat.get("blend_mode") == "transparent"
        eff_cast = (not is_trans) if cast_shadows is None else bool(cast_shadows and not is_trans)
        return {
            "prop_id": f"{cid}_{prop_id}",
            "source_theme": cid,
            "source_ab": self.pack_source_ab(cid),
            "mesh_path": mesh_rel,
            "material": mat,
            "align": align,
            "fit_xy": round(float(fit_xy), 4),
            "cast_shadows": eff_cast,
        }


# ---------------------------------------------------------------------------
# A-Class Official Native-Effect Tile Catalog
# ---------------------------------------------------------------------------
A_CLASS_NATIVE_EFFECTS: dict[str, dict[str, Any]] = {
    "tile_healing": {
        "name": "医疗符文",
        "description": "Continuously restores HP to allied operators deployed on this tile (official S_patch_9 cyan medical cross overlay).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "flat_decal",
    },
    "tile_volcano": {
        "name": "热泵通道",
        "description": "Periodically erupts with Arts damage to ground units standing on it (verbatim official main_04-06 S_playground_fire5 dark volcanic magma-cracked base tile + native map_eruption_02 glowing vent VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "mesh_3d",
        "native_effect_prefab": "map_eruption_02",
    },
    "tile_volspread": {
        "name": "岩浆喷射处",
        "description": "Volcanic eruption highland vent that spreads magma across adjacent tiles (verbatim official act3d0_08 S_playground_small_volcano + native tile_volcano_02 VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "mesh_3d",
        "native_effect_prefab": "tile_volcano_02",
    },
    "tile_infection": {
        "name": "活性源石",
        "description": "Boosts ATK & ASPD while continuously draining HP (native glowing Originium crystal tile).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_promote_01",
    },
    "tile_corrosion": {
        "name": "腐蚀地面",
        "description": "Reduces DEF of units deployed on this tile (native corrosive acid puddle effect).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_cave_02",
    },
    "tile_defup": {
        "name": "防御符文",
        "description": "Grants bonus DEF to allied units deployed on this tile (official S_common_nopass_035 golden shield rune overlay).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "flat_decal",
    },
    "tile_bigforce": {
        "name": "特种战术点",
        "description": "Amplifies push/pull shift force of operators deployed on this tile (official S_common_nopass_11 kinetic shift-force burst overlay).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "flat_decal",
    },
    "tile_gazebo": {
        "name": "防空符文",
        "description": "Boosts ranged unit anti-air effectiveness on this highland tile (official S_patch_22 winged AA crosshair overlay).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "flat_decal",
    },
    "tile_smog": {
        "name": "烟雾格",
        "description": "Provides concealment / dodge effect on ground tiles (native smoke cloud effect).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "tile_smog",
    },
    "tile_mire": {
        "name": "沼泽地",
        "description": "Bog / mire tile that slows movement and interacts with act22side reed mechanics (native effect).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_rcm_crate": {
        "name": "推荐障碍点",
        "description": "Tactical hint tile marking recommended roadblock/crate placement (native map_box_01 ground outline).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_box_01",
    },
    "tile_rcm_operator": {
        "name": "推荐部署位",
        "description": "Tactical hint tile marking recommended operator deployment (native map_character_01 glowing white target ring & arrow; zero decal needed).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_character_01",
    },
    "tile_creep": {
        "name": "溟痕地面",
        "description": "Seaborn Netherbrand spreading creep road tile (CreepTile: mode=0 clean, mode=1 spreads 5-direction native map_028_juntan_range_* VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_028_juntan_range_down_A",
    },
    "tile_creepf": {
        "name": "不可部署溟痕地面",
        "description": "Unbuildable Seaborn Netherbrand spreading creep tile (CreepTile: mode=0 clean, mode=1 spreads native map_028_juntan_range_* VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_028_juntan_range_down_A",
    },
    "tile_yinyang_road": {
        "name": "晦明之路",
        "description": "act16d5 Yin-Yang polarity road tile (dynamic=0.0 Yin '晦' -> native map_yin_conversion_01; dynamic=1.0 Yang '明' -> native map_yang_conversion_01).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_yin_conversion_01",
    },
    "tile_yinyang_wall": {
        "name": "晦明之台",
        "description": "act16d5 Yin-Yang polarity highland tile (dynamic=0.0 Yin '晦' -> native map_yin_conversion_01; dynamic=1.0 Yang '明' -> native map_yang_conversion_01).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_yin_conversion_01",
    },
    "tile_yinyang_switch": {
        "name": "晦明转换格",
        "description": "act16d5 Yin-Yang polarity flip tile toggling crossing enemies between Yin & Yang (native map_attribute_conversion_01).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_attribute_conversion_01",
    },
    "tile_act56side_dream_road": {
        "name": "梦境地面",
        "description": "act56side Dreamkeeper road tile with native map_v080_trap_01 dream-realm VFX.",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_v080_trap_01",
    },
    "tile_act56side_dream_wall": {
        "name": "梦境高台",
        "description": "act56side Dreamkeeper highland tile with native map_v080_trap_01 dream-realm VFX.",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_v080_trap_01",
    },
    "tile_ftstart": {
        "name": "草毯侵入点",
        "description": "act41side foliage-carpet spawn/spread origin tile (native enemy_ftprg_tile_start VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "enemy_ftprg_tile_start",
    },
    "tile_act27side": {
        "name": "蒸汽池格",
        "description": "act27side hot-spring vapor pool tile (native mapeff_pool_outline_01 outline VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "ALL",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "mapeff_pool_outline_01",
    },
    "tile_sleep_road": {
        "name": "入梦砖",
        "description": "act42side slumber road tile linking dream enemies & units (native map_061_range_01 VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_061_range_01",
    },
    "tile_sleep_wall": {
        "name": "入梦高台",
        "description": "act42side slumber highland tile (native map_061_range_01 VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "map_061_range_01",
    },
    "tile_bnspck_road": {
        "name": "幸运宝座",
        "description": "act44side Lucky Throne dynamic buff tile (DynamicBuffTileFixed native glowing VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_toxic": {
        "name": "源石污染区",
        "description": "main_14 unbuildable Originium contamination zone (DynamicBuffTileFixed dynamic=1.0 native storm VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_toxicroad": {
        "name": "源石污染地面",
        "description": "main_14 deployable Originium contamination road (DynamicBuffTileFixed dynamic=1.0 native storm VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_toxicwall": {
        "name": "源石污染高台",
        "description": "main_14 deployable Originium contamination highland (DynamicBuffTileFixed dynamic=1.0 native storm VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_toxichill": {
        "name": "不可部署污染高台",
        "description": "main_14 unbuildable Originium contamination highland (DynamicBuffTileFixed dynamic=1.0 native storm VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_mpprts_enemy_born": {
        "name": "未授权重构界面",
        "description": "main_15 PRTS unauthorized reconstruction spawn tile (native PRTS glitch portal VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_steam": {
        "name": "隐焰",
        "description": "sandbox_1 subterranean volcanic steam vent tile (native _castEffect='tile_steam' eruption VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
        "native_effect_prefab": "tile_steam",
    },
    "tile_pollution_road": {
        "name": "污染地面",
        "description": "Dynamic cropland / spectral pollution deployable road tile (DynamicBuffTileFixed native VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_pollution_roadf": {
        "name": "不可部署污染地面",
        "description": "Dynamic cropland / main_16 spectral pollution unbuildable road tile (DynamicBuffTileFixed native VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_pollution_wall": {
        "name": "污染高台",
        "description": "Dynamic cropland / spectral pollution deployable highland tile (DynamicBuffTileFixed native VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_pollution_wallf": {
        "name": "不可部署污染高台",
        "description": "Dynamic cropland / spectral pollution unbuildable highland tile (DynamicBuffTileFixed native VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_replace_road": {
        "name": "交接地面",
        "description": "act54side Laterano relay-replace deployable road tile (native relay swap VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_replace_wall": {
        "name": "交接高台",
        "description": "act54side Laterano relay-replace deployable highland tile (native relay swap VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_dygmny_1": {
        "name": "化境地块·地面",
        "description": "ro5 Sui Garden transformation deployable road tile (native golden transformation glow VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_dygmny_2": {
        "name": "化境地块·禁区",
        "description": "ro5 Sui Garden transformation unbuildable road tile (native golden transformation glow VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_dygmny_3": {
        "name": "化境地块·高台",
        "description": "ro5 Sui Garden transformation deployable highland tile (native golden transformation glow VFX).",
        "default_height_type": "HIGHLAND",
        "default_buildable_type": "RANGED",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_sandrope": {
        "name": "悬索桥起点",
        "description": "act39side salt-desert suspension-rope anchor deployable road tile (keep Z-flush for cannon/rope mechanics).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_sandrope_2": {
        "name": "悬索桥起点·禁区",
        "description": "act39side salt-desert suspension-rope anchor unbuildable road tile (keep Z-flush).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_xbdpsea": {
        "name": "生息深水",
        "description": "sandbox_1 / sandbox_2 deep wading water tile (ALL buildable & passable; pairs with Option B scope='tiles' spine_intersect=True surface_z=-0.31).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "ALL",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_richfd": {
        "name": "太阳谷预开发地块",
        "description": "sandbox_2 fertile farmland tile for resource gathering & cultivation (LOWLAND MELEE ALL).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_flower": {
        "name": "鲜花格",
        "description": "Legion Stationary Security Service fragrant flower deployable tile (lt06_06, native flower aura).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_flowerf": {
        "name": "鲜花格·禁区",
        "description": "Legion Stationary Security Service unbuildable fragrant flower tile (lt06_06).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_deepwater": {
        "name": "深水区",
        "description": "Deep unwalkable water tile (act12side / act3d0; FLY_ONLY, pairs with water layer & trap_040_canoe).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "FLY_ONLY",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_deepsea": {
        "name": "可涉深水区",
        "description": "Dossoles / tidewater deployable deepsea tile (act12side_06; ALL buildable & passable, pairs with tide water).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "ALL",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_corrosion_2": {
        "name": "重度腐蚀地面",
        "description": "sandbox_1 heavy corrosive ground tile reducing DEF (keep Z-flush for native acid VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_duel_grassland": {
        "name": "隐匿模块",
        "description": "Camouflage grassland stealth tile granting concealment to deployed units (ALL buildable & passable).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "ALL",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_cnvfuse": {
        "name": "引线地块",
        "description": "act38side Carnival firework-fuse deployable road tile (keep Z-flush for native fuse-burn VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_cnvfuse_fbd": {
        "name": "引线地块·禁区",
        "description": "act38side Carnival firework-fuse unbuildable road tile (keep Z-flush for native fuse-burn VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_passable_wall_forbidden": {
        "name": "不可部署城墙",
        "description": "act23side Yumen unbuildable elevated parapet tile (LOWLAND NONE ALL with native +0.40 height offset).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_ristar_road": {
        "name": "星光通道",
        "description": "act25side Lone Trail deployable starlight gravity lane tile (keep Z-flush).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_ristar_road_forbidden": {
        "name": "星光通道·禁区",
        "description": "act25side Lone Trail unbuildable starlight gravity lane tile (keep Z-flush).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "NONE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
    "tile_character": {
        "name": "字格",
        "description": "Crisis v2 inscribed character buff road tile (keep Z-flush for native glyph VFX).",
        "default_height_type": "LOWLAND",
        "default_buildable_type": "MELEE",
        "default_passable_mask": "ALL",
        "keep_top_z_flush": True,
        "visual_kind": "native_effect",
    },
}

# Verified live PC 2.8.01 D-class trap IDs (every ID audited against live character_table.json!)
_CURATED_TRAP_SPECS: list[tuple[str, str, str]] = [
    ("trap_001_crate", "roadblock", "Deployable / pre-placed standard obstacle crate that reroutes ground enemies."),
    ("trap_002_emp", "active_device", "Shock / stun emitter device (EMP) that stuns nearby enemies when triggered."),
    ("trap_003_gate", "gate", "Controllable sluice / security gate that opens or closes enemy lanes."),
    ("trap_005_sensor", "detector", "Invisibility-revealing reconnaissance sensor device."),
    ("trap_006_antidr", "anti_air", "Jammer / anti-drone disruption device."),
    ("trap_008_farm", "objective", "Command terminal objective (destroying it deducts 1 life point)."),
    ("trap_009_battery", "aura_prop", "Portable SP supply station '便携式补给站' regenerating SP for adjacent operators (act5d0 / act13d5)."),
    ("trap_010_frosts", "hazard", "Originium Ice Crystal '源石冰晶' periodically chilling & freezing nearby units (main_06 / act13d5)."),
    ("trap_011_ore", "hazard", "Originium altar that periodically pulses Arts damage around itself."),
    ("trap_012_mine", "mine", "Proximity disruption mine detonating on approaching ground enemies."),
    ("trap_013_blower", "hazard", "Originium airflow generator '活性源石流发生器' pulsing Originium wind lanes (act9d0)."),
    ("trap_014_tower", "active_device", "L-44 Gramophone '留声机' capturable faction-flipping Arts tower (act11d0)."),
    ("trap_015_tree", "aura_prop", "Giant mushroom / flora prop granting bonus DEF to adjacent allied operators."),
    ("trap_016_peon", "active_device", "Rhodes Island Temporary Worker '罗德岛临时雇员' clearing giant mushrooms into buildable tiles (act12d0)."),
    ("trap_020_roadblock", "roadblock", "Heavy road obstacle blocking and rerouting enemy paths."),
    ("trap_021_flame", "hazard", "Episode 08 Energy Aggregate '能量聚合体' pulsing Arts fire waves unless destroyed (main_08)."),
    ("trap_022_frosts_friend", "aura_prop", "Episode 08 FrostNova's Originium Ice Crystal '霜星的源石冰晶' shielding allies (main_08)."),
    ("trap_023_ore_friend", "aura_prop", "Episode 08 Patriot's Originium Altar '爱国者的源石祭坛' empowering nearby allies (main_08)."),
    ("trap_024_npcsld", "ally_npc", "Allied Shieldguard NPC holding the line (cannot be healed by allies)."),
    ("trap_025_prison", "active_device", "Mansfield Prison suppression device '禁锢装置' toggling imprisoned enemy state (act15d0)."),
    ("trap_026_inverter", "active_device", "Improved firecracker '改良型二踢脚' inverting Yin/Yang polarity in an area (act16d5)."),
    ("trap_027_stone", "roadblock", "Rubble boulder obstacle altering enemy movement routes."),
    ("trap_032_mound", "cover", "Earthwork mound blocking directional sandstorms."),
    ("trap_037_airsup", "active_device", "Mobile Tactical Hangar '可移动战术机库' supporting airborne/tactical ops (act18d0)."),
    ("trap_038_dsbell", "aura_prop", "Under Tides Emergency Rescue Facility '应急救治设施' soothing Nervous Impairment & healing allies (act18d3)."),
    ("trap_039_dstnta", "hazard", "Under Tides First-To-Talk brood spawn '子代' emerging from deep-sea zones (act18d3)."),
    ("trap_040_canoe", "deploy_platform", "Dossoles floating assault boat allowing melee deployment on water (act12side)."),
    ("trap_041_fcanon", "active_device", "Dossoles coastal flare / splash cannon turret (act12side)."),
    ("trap_042_tidectrl", "env_controller", "Dossoles tidewater control switch (act12side)."),
    ("trap_046_oxygen", "aura_prop", "Dossoles waterproof oxygen supply node (act12side)."),
    ("trap_043_dupilr", "destructible", "Cracked stone pillar collapsible by adjacent allied attacks (main_09)."),
    ("trap_044_duruin", "roadblock", "Battlefield ruin obstacle formed by collapsed pillars redirecting enemy paths (main_09)."),
    ("trap_045_dublst", "active_device", "Episode 9 Blasting Device '爆破装置' detonating to topple cracked pillars and damage enemies (main_09)."),
    ("trap_048_neonlamp", "light_source", "Kazimierz neon spotlight illuminating darkness tiles (act13side)."),
    ("trap_049_candle", "light_source", "Kazimierz mobile knight candle illuminating surrounding darkness (act13side)."),
    ("trap_050_blizzard", "env_controller", "Kjerag blizzard wind-direction controller (act14side)."),
    ("trap_051_vultres", "objective", "Crimson Solitaire Unowned Wealth '无主的财富' treasure chest yielding ingots when broken (ro1)."),
    ("trap_056_sfsuifire", "active_device", "Invitation to Wine Dantian furnace '丹田' buffing/transforming Sui constructs (act15side)."),
    ("trap_057_wpnsts", "active_device", "Guide Ahead Gelato Stop '“冰淇淋机”' contested by allies & Laterano ammo units (act16side)."),
    ("trap_058_gunctrl", "env_controller", "Londinium Secondary Defense Cannon '伦蒂尼姆城防副炮' locking on highest-block unit with orbital strike (main_10)."),
    ("trap_061_creep", "hazard", "Nethersea Brand spreading creep node (act17side)."),
    ("trap_062_magicstart", "active_device", "Leithanien Magic Circuit emitter '低音号' radiating Arts flux along connected tiles (act18side)."),
    ("trap_063_magicturn", "active_device", "Leithanien Magic Circuit relay 'L-7 回音壁' redirecting Arts flux beams (act18side)."),
    ("trap_064_magiccircle", "active_device", "Leithanien Magic Circuit resonator '谐振器' amplifying Arts flux across the circuit (act18side)."),
    ("trap_075_bgarmn", "deploy_platform", "Rhine Lab heavy powered exo-suit 'R-31重型动力装甲' boarded by melee operators (act19side)."),
    ("trap_076_bgarms", "deploy_platform", "Rhine Lab upgraded heavy powered exo-suit 'R-31a重型动力装甲' (act19side)."),
    ("trap_077_rmtarmn", "deploy_platform", "Rhine Lab assault powered exo-suit 'R-11突击动力装甲' boarded by ranged operators (act19side)."),
    ("trap_078_rmtarms", "deploy_platform", "Rhine Lab upgraded assault powered exo-suit 'R-11a突击动力装甲' (act19side)."),
    ("trap_079_allydonq", "ally_npc", "Mizuki & Caerula Arbor Tide-Hunt Knight '猎潮的骑士' allied wanderer fighting Seaborn (ro2)."),
    ("trap_080_garage", "active_device", "Ideal City self-driving car launcher '自走车出发点' dispatching autonomous vehicles (act20side)."),
    ("trap_081_turngear", "active_device", "Ideal City directional turn track '自走车单行道' steering self-driving cars (act20side)."),
    ("trap_086_larva", "hazard", "Episode 11 Drifting Branch '“汲营枯枝”' pulsing damage & spawning Dublinn/Sarkaz branches (main_11)."),
    ("trap_087_allady", "active_device", "Episode 11 Allerdale's Protection '阿勒黛的卫护' deployable tactical barrier/buff token (main_11)."),
    ("trap_092_vgctrl", "env_controller", "Il Siracusano Blood Ledger / Vengeance controller '复仇黑手' triggering Purge time & assassin branches (act21side)."),
    ("trap_097_hstone", "roadblock", "Yumen heavy stone barricade / movable block (act23side)."),
    ("trap_098_mire", "hazard", "Reed-mire hazard node interacting with fire/water states (act22side)."),
    ("trap_103_ymdgct", "active_device", "Yumen siege catapult / mechanism controller (act23side)."),
    ("trap_108_smbox", "objective", "Expeditioner's Joklumarkar Sami Treasure Chest '宝箱' yielding supplies when opened (ro3)."),
    ("trap_109_smrbox", "objective", "Expeditioner's Joklumarkar Sami Spiked Chest '尖刺宝箱' reflecting damage while broken (ro3)."),
    ("trap_110_smbbox", "hazard", "Expeditioner's Joklumarkar Sami Giant Shell Vine '巨壳藤蔓' trap chest triggering ambush branch (ro3)."),
    ("trap_111_wdfarm", "objective", "Episode 12 street emergency supply cache '街头应急储备' interacting with spy/sight mechanics (main_12)."),
    ("trap_117_ltstat", "destructible", "Laterano monastery holy statue '圣像' collapsing onto tiles when destroyed (act26side)."),
    ("trap_118_rockfl", "destructible", "Cracked monastery wall '塌落的墙垣' collapsing to block or open paths (act26side)."),
    ("trap_119_rdrepair", "active_device", "Spare timber '备用木材' deployable to reinforce or repair broken tile_woodrd walkways (act26side)."),
    ("trap_120_rdblock", "roadblock", "Worn wooden fence barrier '破旧的木篱' blocking enemies & civilians (act26side)."),
    ("trap_121_gractrl", "gravity_controller", "Rhine Lab gravity-axis control terminal (act25side Lone Trail)."),
    ("trap_122_stmpq", "active_device", "Siesta volcano hot-spring vapor fountain '景观喷泉' spraying white/pink steam clouds (act27side)."),
    ("trap_123_stmbot", "active_device", "Deployable vapor soda bottle '水汽汽水瓶' detonating to purify/switch steam clouds (act27side)."),
    ("trap_124_eradio", "hazard", "Volcanic waste-heat vent '废热喷口' emitting thermal vapor pulses (act27side)."),
    ("trap_125_bonore", "hazard", "Episode 13 Blood Altar '唤血祭坛' channeling Crimson Torrent & spawning blood threats (main_13)."),
    ("trap_126_outset", "active_device", "Episode 13 Bomb Payload '爆弹装填点' launching Sarkaz explosive payloads along branch routes (main_13)."),
    ("trap_127_bldore", "hazard", "Episode 13 Blood Throne '血王座' empowering Crimson Torrent battlefield hazards (main_13)."),
    ("trap_134_condtr", "active_device", "Zwillingstürme tuning node '调谐节点' synchronizing resonance portals & buffs (act29side)."),
    ("trap_135_portlent", "active_device", "Zwillingstürme Annihilation Aspect '湮灭之相' deployable portal entrance (act29side)."),
    ("trap_136_portlexi", "active_device", "Zwillingstürme Creation Aspect '创生之相' linked portal exit (act29side)."),
    ("trap_137_winfire", "aura_prop", "Kjerag emergency heater '紧急供暖器' thawing frozen units & warming nearby tiles (act30side)."),
    ("trap_138_winstone", "roadblock", "Kjerag winter stone barricade / shelter block '冰墙' (act30side)."),
    ("trap_139_dhtl", "env_controller", "Dahuang irrigation pump / clean-water sluice device (act31side)."),
    ("trap_140_dhsb", "env_controller", "Dahuang blight-purification pump station (act31side)."),
    ("trap_146_dhdcr", "aura_prop", "Dahuang harvest shrine / paddy blessing node (act31side)."),
    ("trap_147_spblls", "active_device", "Babel Arts ballista turret '巫术弩炮' firing along chain lanes (act33side)."),
    ("trap_148_amblls", "hazard", "Babel shadow portal gate '幽影门扉' interacting with chain links (act33side)."),
    ("trap_155_aegiret", "active_device", "Aegir deep-sea purification / resonance beacon (act34side)."),
    ("trap_156_dsshell", "hazard", "Seaborn Netherbrand shell spawning / amplifying creep (act34side)."),
    ("trap_157_bounc2", "hazard", "Seaborn symbiotic bouncing node interacting with creep (act34side)."),
    ("trap_158_lrsteam", "ally_npc", "Episode 14 Steam Knight ally '查尔斯·林奇' (main_14)."),
    ("trap_159_lrcore", "active_device", "Episode 14 Originium Core Amplifier '核心增幅器' empowering nearby units/storms (main_14)."),
    ("trap_160_lrlgun", "active_device", "Episode 14 Torrent Beam Emitter '洪流束激发器' firing lane-clearing Arts beams (main_14)."),
    ("trap_161_lrcage", "active_device", "Episode 14 Withered Altar '枯朽祭坛' deployable device (main_14)."),
    ("trap_162_lrctrl", "env_controller", "Episode 14 Originium Contamination controller '十四章机制控制器' (main_14)."),
    ("trap_164_lrsiege", "active_device", "Episode 14 siege artillery platform (main_14)."),
    ("trap_181_sgray", "active_device", "Sargon crystal-clearing pylon '结晶消除桩' shattering pure crystals in a cross/line (act35side)."),
    ("trap_182_sglink", "active_device", "Sargon Pure Crystal '纯净结晶' linking rays & amplifying Arts/clear combos (act35side)."),
    ("trap_184_vtarsn", "active_device", "Victoria Arsenal Command Platform '军工厂指令平台' issuing tactical fire support (act37side)."),
    ("trap_186_cnvfwks", "active_device", "Carnival fireworks launcher device (act38side)."),
    ("trap_196_cnnon", "active_device", "Salt-desert ship cannon launching enemies/projectiles along branch routes (act39side)."),
    ("trap_211_cjgtow", "active_device", "Such is the Joy of Our Reunion warm kitchen hearth '火灶' summoning auspicious creatures (act40side)."),
    ("trap_212_cjbtow", "active_device", "Such is the Joy of Our Reunion abandoned hearth '废弃火灶' spawning culinary spirits (act40side)."),
    ("trap_218_fttree", "cover", "Tara forest thicket '树丛' interacting with foliage carpet propagation (act41side)."),
    ("trap_219_fttreant", "roadblock", "Tara living barrier '盾与墙' fortifying foliage lanes (act41side)."),
    ("trap_221_ftshad", "hazard", "Tara hollow husk '空壳' emerging from foliage carpet tiles (act41side)."),
    ("trap_222_rgdysm", "hazard", "Sui Garden carved totem '雕伥' periodically summoning unharmful talisman constructs (ro5)."),
    ("trap_227_mpweak", "active_device", "Episode 15 PRTS Weakening Node '弱化节点' debuffing reconstructed enemies (main_15)."),
    ("trap_229_mpcata", "active_device", "Episode 15 chilled vending machine '冰镇饮料机' (main_15)."),
    ("trap_230_mpcatab", "active_device", "Episode 15 heated vending machine '加热饮料机' (main_15)."),
    ("trap_231_mpgrou", "active_device", "Episode 15 FrostNova echo '寒灾回响' (main_15)."),
    ("trap_232_mpgroub", "active_device", "Episode 15 blizzard shadow '风雪中的影子' (main_15)."),
    ("trap_233_mpmage", "active_device", "Episode 15 stable Sarkaz caster crystal '稳定态萨卡兹术师结晶' (main_15)."),
    ("trap_234_mpmageb", "active_device", "Episode 15 active Sarkaz caster crystal '活性态萨卡兹术师结晶' (main_15)."),
    ("trap_235_hlnpcm", "ally_npc", "Laterano Saint Statue Performer '圣徒像扮演者' interacting with slumber mechanics (act42side)."),
    ("trap_236_hlnpcs", "ally_npc", "Laterano Sanctum Marksman Performer '圣堂射手扮演者' (act42side)."),
    ("trap_237_hlnpcb", "ally_npc", "Laterano Sanctum Caretaker Performer '圣堂保育员扮演者' (act42side)."),
    ("trap_247_crfilm", "active_device", "Red Velvet studio film camera '摄影机' sweeping stage lighting & filming zones (act43side)."),
    ("trap_248_crprop", "light_source", "Red Velvet studio lighting prop '打光道具' illuminating film set zones (act43side)."),
    ("trap_250_hlctrl", "env_controller", "Laterano Sacrament of Seeking Roots '寻根圣事' stage controller (act42side)."),
    ("trap_251_buftrp", "env_controller", "Sui Garden Relic Hub '遗物中枢' coordinating Sui transformation tiles & buffs (ro5)."),
    ("trap_252_pckstp", "active_device", "act44side Destiny Strike launcher '天命来袭' (act44side)."),
    ("trap_253_boxnma", "active_device", "act44side Pressure Relief Helper '压力舒缓帮手' (act44side)."),
    ("trap_254_boxmac", "active_device", "act44side Pressure Zeroing Helper '压力归零帮手' (act44side)."),
    ("trap_255_pckzhn", "active_device", "act44side '斩' slash token card (act44side)."),
    ("trap_257_muulct", "light_source", "act45side Psychedelic Reflection Mirror '迷幻反射镜' redirecting light beams across dream rooms (act45side)."),
    ("trap_264_xdplat", "deploy_platform", "Kjerag avalanche highland platform linked to rockfall branch (act46side)."),
    ("trap_265_xdice1", "objective", "Kjerag Saintess ice statue protected from avalanches (act46side)."),
    ("trap_267_xdmac1", "active_device", "Kjerag avalanche trigger device initiating controlled snowslides (act46side)."),
    ("trap_268_xdmac2", "active_device", "Kjerag snow-anchor stabilizer device halting avalanche buildup (act46side)."),
    ("trap_269_xdmac3", "cover", "Kjerag snow-shield barrier protecting adjacent operators from avalanches (act46side)."),
    ("trap_270_spawnp", "hazard", "Episode 16 hidden mine shaft '隐蔽矿道' spawning underground threats (main_16)."),
    ("trap_271_fowstn", "hazard", "Episode 16 heavily contaminated facility '严重污染设施' radiating dynamic pollution (main_16)."),
    ("trap_272_nomstn", "roadblock", "Episode 16 obstructing rock wall '阻道岩壁' shaping lane geometry (main_16)."),
    ("trap_273_pycgp", "active_device", "Monster Hunter collab guard-point counter '不完全充能反击' (act50side)."),
    ("trap_274_pyctrn", "active_device", "Monster Hunter collab bubble torrent surge '泡影流大冲击' (act50side)."),
    ("trap_275_pycfly", "active_device", "Monster Hunter collab Wirebug flash strike '翔虫闪击' (act50side)."),
    ("trap_276_pycstp", "active_device", "Monster Hunter collab binding Ironsilk '束缚铁虫丝' (act50side)."),
    ("trap_277_pycblk", "cover", "Monster Hunter collab crag perch '盘踞岩峰' (act50side)."),
    ("trap_279_pirene", "active_device", "Minos Pirene fountain basin '喷泉水池' pulsing sanctuary water mechanics (act48side / camp_r_34)."),
    ("trap_281_ctlrol", "active_device", "Monster Hunter collab Wyvern Riding: Reverse-Shell Turtle '御龙：反壳龟' (act50side)."),
    ("trap_282_ctlspy", "active_device", "Monster Hunter collab Wyvern Riding: Shadowsilk Spider '御龙：影丝蛛' (act50side)."),
    ("trap_283_ctlblk", "active_device", "Monster Hunter collab Wyvern Riding: Crag-Armor Beast '御龙：岩甲兽' (act50side)."),
    ("trap_284_ctlzog", "active_device", "Monster Hunter collab Wyvern Riding: Zinogre '御龙：雷狼龙' (act50side)."),
    ("trap_285_tjggt", "roadblock", "Movable-type printing ridge obstacle '山脊' (act49side)."),
    ("trap_286_tjgsd", "active_device", "Movable-type book-knife token triggering / manipulating word imprints '书刀' (act49side)."),
    ("trap_287_baizi", "active_device", "Movable-type severed-character blank glyph block '断' (act49side)."),
    ("trap_289_zicai", "active_device", "Movable-type Fortune glyph block '财字' granting DP/rewards (act49side)."),
    ("trap_290_zishi", "active_device", "Movable-type Provision glyph block '食字' restoring HP/buffs (act49side)."),
    ("trap_291_zibin", "active_device", "Movable-type Soldier glyph block '兵字' enhancing combat stats (act49side)."),
    ("trap_292_zishan", "roadblock", "Movable-type Mountain glyph block '山字' forming high-ground terrain (act49side)."),
    ("trap_294_ziyou", "active_device", "Movable-type Ally glyph block '友字' supporting nearby operators (act49side)."),
    ("trap_295_ziyin", "active_device", "Movable-type Seal glyph block '印字' pulsing printing-press strikes (act49side)."),
    ("trap_316_ubtower", "light_source", "act51side watchtower sector beacon '警戒塔' scanning patrol cones (act51side)."),
    ("trap_317_ubprison", "objective", "act51side detention cell '禁闭所' holding captive targets (act51side)."),
    ("trap_318_ubodst", "active_device", "act51side disguise kit '伪装工具' masking units from watchtower detection (act51side)."),
    ("trap_329_rift", "hazard", "Episode 17 Phase Transition leak marker '泄漏标记' interacting with env_v073_mainline17_ctrl (main_17)."),
    ("trap_338_almytw", "active_device", "act52side alchemy energy beam emitter '能量束发生台' channeling power across alchemy bricks (act52side)."),
    ("trap_340_dctnode", "active_device", "Lucid-dream resonance chain node linking dream tiles & dreamers (act56side)."),
    ("trap_341_dsjtzd", "mine", "Trench warfare remote demolition grenade '自爆榴弹' (act55side)."),
    ("trap_342_dsjhye", "active_device", "Trench warfare flip-bridge shutter '翻板' (act55side)."),
    ("trap_343_shmetr", "active_device", "Rogue 6 Storm Altar '祭台' interacting with env_047_rogue6_storm (ro6)."),
    ("trap_344_shadvr", "ally_npc", "Rogue 6 Expedition Explorer '探险者' interacting with Blackstream Forest stages (ro6)."),
    ("trap_347_dsjfye", "active_device", "Trench warfare flip-bridge shutter variant '翻板' (act55side)."),
    ("trap_348_shadvr2", "ally_npc", "Rogue 6 Expedition Explorer variant '探险者' interacting with Blackstream Forest stages (ro6)."),
    ("trap_355_dsjsye", "active_device", "Trench warfare flip-bridge shutter variant '翻板' (act55side)."),
    ("trap_413_hiddenstone", "destructible", "Sandbox destructible resource rock blocking secret paths (sandbox_1)."),
    ("trap_415_trademan", "ally_npc", "Sandbox 2 Oasis Liaison '联络员' interactive camp/trade NPC (sandbox_2)."),
    ("trap_459_xblight", "light_source", "Sandbox expedition beacon revealing fog-of-war cells (sandbox_1)."),
    ("trap_516_xb2wod", "destructible", "Sandbox 2 Timber Thicket '杂木林' harvestable wood resource node (sandbox_2)."),
    ("trap_517_xb2stn", "destructible", "Sandbox 2 Giant Boulder '巨大岩石' harvestable stone resource node (sandbox_2)."),
    ("trap_518_xb2irn", "destructible", "Sandbox 2 Strange Ore Vein '奇异矿脉' harvestable iron resource node (sandbox_2)."),
    ("trap_519_xb2dmn", "destructible", "Sandbox 2 Gleaming Ore Vein '澄亮矿脉' harvestable rare mineral node (sandbox_2)."),
    ("trap_520_xb2cve", "hazard", "Sandbox 2 Wilds Lair '巢穴' enemy den/spawner node (sandbox_2)."),
    ("trap_521_xb2cmp", "objective", "Sandbox 2 Abandoned Mobile Battle Tower '废弃移动战塔' reclaimable fort node (sandbox_2)."),
    ("trap_522_xb2dor", "destructible", "Sandbox 2 Clearable Material Gate '待清理材料' opening room exits when cleared (sandbox_2)."),
    ("trap_760_skztzs", "objective", "Sarkaz Roguelike Spine of Epoch '年代之刺' high-aggro construct dropping Thoughts on defeat (ro4)."),
    ("trap_764_skzshp", "aura_prop", "Sarkaz Roguelike Packbeast Traveler '驮兽旅行家' generating +2 DP every 5s (ro4)."),
]


def _load_verified_traps() -> dict[str, dict[str, Any]]:
    live_chars: dict[str, Any] = {}
    char_path = resolve_client_data_file("character_table.json") or LIVE_CHAR_TABLE_PATH
    if char_path.is_file():
        raw_live = json.loads(char_path.read_text(encoding="utf-8"))
        live_chars = raw_live.get("Characters") if isinstance(raw_live.get("Characters"), dict) else raw_live

    ref_chars: dict[str, Any] = {}
    if REF_CHAR_TABLE_PATH.is_file():
        ref_chars = json.loads(REF_CHAR_TABLE_PATH.read_text(encoding="utf-8"))

    traps: dict[str, dict[str, Any]] = {}
    for trap_id, category, summary in _CURATED_TRAP_SPECS:
        if live_chars and trap_id not in live_chars:
            raise RuntimeError(f"Trap {trap_id!r} not found in live client character_table.json!")
        ref = ref_chars.get(trap_id) or {}
        live = live_chars.get(trap_id) or {}
        official_name = str(ref.get("name") or live.get("Name") or live.get("name") or trap_id)
        official_desc = str(ref.get("description") or live.get("Description") or live.get("description") or "")
        traps[trap_id] = {
            "trap_id": trap_id,
            "official_name": official_name,
            "official_description": official_desc,
            "category": category,
            "summary": summary,
            "verified_in_live_client": bool(live_chars and trap_id in live_chars),
            "token_inst_template": {
                "position": {"row": 0, "col": 0},
                "direction": 0,
                "hidden": False,
                "alias": None,
                "uniEquipIds": None,
                "showSpIllust": False,
                "masterInfos": None,
                "inst": {
                    "characterKey": trap_id,
                    "level": 1,
                    "phase": 0,
                    "favorPoint": 0,
                    "potentialRank": 0,
                },
                "skillIndex": 0,
                "mainSkillLvl": 1,
                "skinId": None,
                "tmplId": None,
                "overrideSkillBlackboard": None,
                "overrideTalents": None,
            },
        }
    return traps


def _prune_stale_assets(out_dir: Path, keep_rel_paths: set[str]) -> None:
    """Remove any legacy hand-drawn decals/ directory or unreferenced asset files."""
    legacy_decals = out_dir / "decals"
    if legacy_decals.exists():
        shutil.rmtree(legacy_decals)
    for sub in ("tiles", "props", "textures"):
        sdir = out_dir / sub
        if not sdir.is_dir():
            continue
        for f in list(sdir.iterdir()):
            if f.is_file():
                rel = f"{sub}/{f.name}"
                if rel not in keep_rel_paths:
                    f.unlink()


def export_common_functional_pack(
    *,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
    out_dir: Path = DEFAULT_OUT_DIR,
    workers: int = 1,
) -> dict[str, Any]:
    """Export ``_common_functional/`` using 100% verbatim official Arknights client assets."""
    out_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = out_dir / "_staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)

    imp = _AssetImporter(theme_packs_root, out_dir, staging_dir)
    ab_win_root = _get_ab_win_root()
    skipped_historical_tiles: list[str] = []
    try:
        # -------------------------------------------------------------------
        # 1. Flat Floor-Rune Overlays (6 tileKeys — 100% VERBATIM official S_patch
        #    meshes + theme *_common PBR textures via TileStyleRule.overlay_mesh,
        #    100% same-origin & coordinate-grounded per #218!)
        # -------------------------------------------------------------------
        speedup_ab = _find_ab_by_prefix(
            ab_win_root
            / "battle"
            / "prefabs"
            / "levelprefabs"
            / "activities"
            / "act3autochess"
            / "level_act3autochess_m12"
            / "level_act3autochess_m12_sub_01",
            "level_act3autochess_m12_sub_01.12ed5b.ab",
            "level_act3autochess_m12_sub_01",
        )
        if workers > 1:
            imp.prewarm_donors(
                [
                    ("main_02-10", False, None),
                    ("main_03-08", False, None),
                    ("act13side_09", False, None),
                    ("act13d5_ex04", False, None),
                    ("main_02-08", False, None),
                    ("act3autochess_m12_sub_01", True, speedup_ab),
                    ("main_04-06", False, None),
                    ("act12d0_ex04", False, None),
                    ("act14side_06", False, None),
                    ("act22side_01", True, None),
                    ("act47side_08", True, None),
                    ("act26side_02", True, None),
                    ("act18side_ex07", False, None),
                    ("act18side_05", False, None),
                    ("act55side_04", False, None),
                    ("act33side_04", False, None),
                    ("act41side_ex01", False, None),
                    ("act41side_07", False, None),
                    ("sandbox1_10", False, None),
                    ("act52side_08", True, None),
                    ("act53side_08", True, None),
                    ("camp_r_34", True, None),
                    ("act12d0_02", True, None),
                ],
                workers=workers,
            )
        flat_rune_specs: list[
            tuple[
                str,
                str,
                str,
                str,
                str,
                str,
                str,
                str,
                float,
                list[float] | None,
                list[list[int]],
                bool,
                Path | None,
            ]
        ] = [
            # (tileKey, cn_name, desc, ht, bt, pm, donor_stage, asset_id, xy_fit, tint_override, verified_cells, standalone, ab_override)
            (
                "tile_healing",
                "医疗符文",
                "Continuously restores HP to allied operators (verbatim official main_02-10 S_patch_9 cyan medical cross + TX_LM_Roof_common_A).",
                "LOWLAND",
                "MELEE",
                "ALL",
                "main_02-10",
                "s_patch_d034d3ec2e",
                0.90,
                [1.0, 1.0, 1.0],
                [[2, 6], [3, 4], [6, 4], [6, 7]],
                False,
                None,
            ),
            (
                "tile_defup",
                "防御符文",
                "Grants bonus DEF to allied units (verbatim official main_03-08 S_common_nopass_035 golden shield + T_wilds_common_A).",
                "LOWLAND",
                "MELEE",
                "ALL",
                "main_03-08",
                "s_common_nopass_231193c013",
                0.90,
                None,
                [[1, 9], [2, 7], [3, 5], [4, 5], [5, 7], [6, 9]],
                False,
                None,
            ),
            (
                "tile_defbreak",
                "防御下降",
                "Reduces DEF of units on this tile (verbatim official act13side_09 S_patch76 crimson cracked shield + TX_KXML2_common).",
                "LOWLAND",
                "MELEE",
                "ALL",
                "act13side_09",
                "s_patch_ccd601355a",
                0.86,
                [1.0, 1.0, 1.0],
                [[2, 5], [3, 5], [3, 6], [4, 5], [4, 6], [5, 6]],
                False,
                None,
            ),
            (
                "tile_bigforce",
                "特种战术点",
                "Amplifies push/pull shift force (verbatim official act13d5_ex04 S_common_nopass_11 amber shift-force burst + T_wilds_common_A).",
                "LOWLAND",
                "MELEE",
                "ALL",
                "act13d5_ex04",
                "s_common_nopass_923d81b293",
                0.90,
                None,
                [[1, 10]],
                False,
                None,
            ),
            (
                "tile_gazebo",
                "防空符文",
                "Boosts ranged anti-air effectiveness on highland (verbatim official main_02-08 S_patch_22 orange winged AA crosshair + TX_LM_Roof_common_A).",
                "HIGHLAND",
                "RANGED",
                "FLY_ONLY",
                "main_02-08",
                "s_patch_509d5155c9",
                0.86,
                [1.0, 1.0, 1.0],
                [[2, 2], [4, 4], [5, 4]],
                False,
                None,
            ),
            (
                "tile_speedup",
                "优化模块",
                "Boosts operator ASPD and enemy move speed (verbatim official act3autochess_m12_sub_01 S_patch4_3 cyan speed-blade + double-chevron module + TX_church_tower_common_D).",
                "LOWLAND",
                "ALL",
                "ALL",
                "act3autochess_m12_sub_01",
                "s_patch_11881351fc",
                0.86,
                [1.0, 1.0, 1.0],
                [[2, 7], [4, 7], [5, 7]],
                True,
                speedup_ab,
            ),
        ]

        flat_decal_fallbacks: dict[str, dict[str, Any]] = {}
        for (
            tk,
            cn_name,
            desc,
            ht,
            bt,
            pm,
            dstage,
            aid,
            xy_fit,
            tint_ov,
            vcells,
            d_standalone,
            d_ab_ov,
        ) in flat_rune_specs:
            ov_mesh, src_ab, src_go = imp.import_overlay_mesh_from_donor(
                dstage,
                aid,
                standalone=d_standalone,
                ab_override=d_ab_ov,
                xy_fit=xy_fit,
                z_offset=-0.010,
                tint_override=tint_ov,
                cast_shadows=False,
            )
            flat_decal_fallbacks[tk] = {
                "name": cn_name,
                "description": desc,
                "visual_kind": "flat_decal",
                "keep_theme_base_tile": True,
                "source_stage": dstage,
                "source_ab": src_ab,
                "source_go": src_go,
                "verified_tile_cells": vcells,
                "default_height_type": ht,
                "default_buildable_type": bt,
                "default_passable_mask": pm,
                "rule": {
                    "overlay_mesh": ov_mesh,
                    "hide_base_surface": False,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            }

        # -------------------------------------------------------------------
        # 2. B-Class 3D & Official Overlay Functional Tiles (29 tileKeys — 100%
        #    same-origin & coordinate-grounded against official stages per #218!)
        # -------------------------------------------------------------------
        # 2.0. Volcanic Heat-Pump Channel (tile_volcano): verbatim official dark charred
        #      volcanic magma-cracked basalt base tile from main_04-06 (S_playground_fire5,
        #      TX_Chernobog_Ground_D2_opaque + _N + _M, z_offset=0.004 flush so native
        #      map_eruption_02 vents/sparks shine unburied right on top!).
        volcano_mesh, volcano_ab, volcano_go = imp.import_tile_mesh_from_donor(
            "main_04-06",
            "s_playground_fire_2286ca78ed",
            xy_fit=0.0,
            z_offset=0.004,
            cast_shadows=True,
            keep_base_plateau=True,
        )

        # 2a. Portals (tile_telin / tile_telout): verbatim glowing yellow-gold IN/OUT
        #     arrows from act12d0_ex04 (TX_jungle_common_A + TX_jungle_common_E)!
        telin_ov, telin_ab, telin_go = imp.import_overlay_mesh_from_donor(
            "act12d0_ex04",
            "s_common_nopass_7d9840aba3",
            xy_fit=0.86,
            z_offset=-0.012,
            cast_shadows=False,
        )
        telout_ov, telout_ab, telout_go = imp.import_overlay_mesh_from_donor(
            "act12d0_ex04",
            "s_common_nopass_dd55afe1b7",
            xy_fit=0.86,
            z_offset=-0.012,
            cast_shadows=False,
        )

        # 2b. Grass (tile_grass): verbatim 3D multi-blade lush grass tuft from act12d0_ex04
        #     (S_Grass_14_087, T_jungle_plants_alpha.png) — ZERO packed-atlas flat decal!
        grass_ov, grass_ab, grass_go = imp.import_overlay_mesh_from_donor(
            "act12d0_ex04",
            "s_grass_a6b7eff393",
            xy_fit=1.02,
            z_offset=0.0,
            cast_shadows=False,
        )

        # 2c. Lone Trail Gravity Button (tile_grvtybtn): verbatim 3-part 3D assembly from act25side_08!
        #     (1) S_outworld_anniu01_08 opaque 3D steel socket housing
        #     (2) S_playground_button_up2 3D raised glowing translucent button pad
        #     (3) S_patch86_up3 official "UP — ATTITUDE SWITCH" label overlay
        grvty_bezel = imp.import_tile_mesh_from_prop(
            "act25side",
            "s_outworld_anniu_88c8f83729",
            xy_fit=0.0,
            z_offset=0.03,
        )
        grvty_button_prop = imp.import_overlay_prop(
            "act25side",
            "s_playground_button_up_7ae9e1b11e",
            from_brush=True,
            align="top_below_surface",
            fit_xy=0.735,
            render_queue_override=2940,
            cast_shadows=False,
        )
        grvty_label_ov = imp.import_tile_mesh_from_prop(
            "act25side",
            "s_patch86_up_7d6ab17cb8",
            xy_fit=0.825,
            z_offset=-0.012,
            cast_shadows=False,
        )
        grvty_label_ov["keep_base_plateau"] = False

        # 2d. Pit / Hole (tile_hole): verbatim 3D recessed sunlit concrete architectural pit shaft
        #     from act31side_08 (S_outworld_groundhole_12, 1.0x1.0x1.657, opaque PBR)!
        hole_shaft = imp.import_tile_mesh_from_prop(
            "act31side",
            "s_outworld_groundhole_96c2f69422",
            xy_fit=0.0,
            z_offset=0.0,
            cast_shadows=False,
        )
        hole_shaft["keep_base_plateau"] = False

        # 2e. Glacial Ice (tile_icestr from act14side_01 BI-1; tile_icetur_{lb,lt,rb,rt}
        #     verbatim pre-oriented sculpted 3D corner ramps strictly from act14side_06 BI-6!)
        ice_variants = [
            imp.import_tile_mesh_from_brush("act14side", "s_playground_icegird_f7bf7eddd4"),
            imp.import_tile_mesh_from_brush("act14side", "s_playground_icegird_0ba1fccb04"),
            imp.import_tile_mesh_from_brush("act14side", "s_playground_icegird_88d08e8152"),
        ]
        icetur_lb_m, icetur_ab, icetur_lb_go = imp.import_tile_mesh_from_donor(
            "act14side_06",
            "s_playground_icegird_57fd13f408",
            xy_fit=0.0,
            z_offset=-0.2822,
            cast_shadows=False,
            keep_base_plateau=False,
        )
        icetur_lt_m, _, icetur_lt_go = imp.import_tile_mesh_from_donor(
            "act14side_06",
            "s_playground_icegird_a53ead78ba",
            xy_fit=0.0,
            z_offset=-0.2822,
            cast_shadows=False,
            keep_base_plateau=False,
        )
        icetur_rb_m, _, icetur_rb_go = imp.import_tile_mesh_from_donor(
            "act14side_06",
            "s_playground_icegird_0f9ebba64e",
            xy_fit=0.0,
            z_offset=-0.2822,
            cast_shadows=False,
            keep_base_plateau=False,
        )
        icetur_rt_m, _, icetur_rt_go = imp.import_tile_mesh_from_donor(
            "act14side_06",
            "s_playground_icegird_7e3becfc23",
            xy_fit=0.0,
            z_offset=-0.2822,
            cast_shadows=False,
            keep_base_plateau=False,
        )

        # 2f. 3D Silvery-White Reeds (tile_reed / tile_reedf / tile_reedw) STRICTLY from
        #     act22side_01 (FC-1, standalone=True — ZERO act31side, ZERO s_outworld_plant!).
        #     Live-verified #220 winning recipe: flags=3 ARKM (NO COLOR0 wind darkening) +
        #     TX_Reedfield_grass_A_alpha.png + ArkCustom/SceneRealtimeLights cutout RQ=2450
        #     ZWrite=1, alpha_cutoff=0.36, metallic=0.0, glossiness=0.12, tint=[1.55,1.50,1.42],
        #     float_overrides={"_Cull": 0.0} (double-sided feathery plumes with crisp depth
        #     interleaving in front of and behind Spine units!).
        _reed_mat_kw: dict[str, Any] = {
            "blend_override": "cutout",
            "alpha_cutoff_override": 0.36,
            "render_queue_override": 2450,
            "metallic_override": 0.0,
            "glossiness_override": 0.12,
            "tint_override": [1.55, 1.50, 1.42],
            "float_overrides": {"_Cull": 0.0},
            "strip_shader_name": True,
        }
        reed_base_road, reed_ab, reed_base_go = imp.import_tile_mesh_from_donor(
            "act22side_01",
            "s_playground_type_f116b38c55",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.02,
        )
        reed_base_fbd, _, reed_fbd_base_go = imp.import_tile_mesh_from_donor(
            "act22side_01",
            "s_playground_type_38f2b72563",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.02,
        )
        reed_base_high, _, reed_high_base_go = imp.import_tile_mesh_from_donor(
            "act22side_01",
            "s_playground_high_5e07b20f4f",
            standalone=True,
            xy_fit=0.0,
            z_offset=-0.0509,
        )
        reed_plume_176, _, reed_p176_go = imp.import_overlay_mesh_from_donor(
            "act22side_01",
            "s_outworld_reeds_0c3f4c49e8",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.24,
            cast_shadows=False,
            **_reed_mat_kw,
        )
        reed_plume_2_21, _, reed_p221_go = imp.import_overlay_mesh_from_donor(
            "act22side_01",
            "s_outworld_reeds_37a51d1586",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.24,
            cast_shadows=False,
            **_reed_mat_kw,
        )
        reed_plume_2_22, _, reed_p222_go = imp.import_overlay_mesh_from_donor(
            "act22side_01",
            "s_outworld_reeds_1dd0dd2c2e",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.24,
            cast_shadows=False,
            **_reed_mat_kw,
        )
        reed_plume_169, _, reed_p169_go = imp.import_overlay_mesh_from_donor(
            "act22side_01",
            "s_outworld_reeds_2ea35f98c3",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.75,
            cast_shadows=False,
            **_reed_mat_kw,
        )
        reed_plume_179, _, reed_p179_go = imp.import_overlay_mesh_from_donor(
            "act22side_01",
            "s_outworld_reeds_b759043b3a",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.75,
            cast_shadows=False,
            **_reed_mat_kw,
        )

        # 2g. Low Fence / Boundary Fence (tile_fence from act16side_02 GA-2: 2/2 verified
        #     S_playground_lowg212 + S_outworld_LowW9 on [[3,4],[5,4]]; tile_fence_bound
        #     from act40side_09 OR-9).
        fence_tile_ga2 = imp.import_tile_mesh_from_brush("act16side", "s_playground_lowg_e4e2621263")
        fence_curb_ga2 = imp.import_tile_mesh_from_prop(
            "act16side",
            "s_outworld_loww_079f0fe018",
            xy_fit=0.0,
            z_offset=0.02,
            cast_shadows=True,
        )
        fence_curb_ga2["keep_base_plateau"] = False
        fence_bound_or9 = imp.import_tile_mesh_from_brush("act40side", "s_playground_low_3be541c84e")

        # 2h. Recessed Pale-White Salt-Desert Quicksand (tile_quicksand) STRICTLY from
        #     act39side_02 (EP-2 — ZERO act35side / act18d0_07!). Live-verified #220 recipe:
        #     verbatim MT_hamada_background (Torappu/Scene/StandardFlowSand, RQ=2000) mounted
        #     in a recessed channel (surface_z_offset=+0.40, world_uv=True) with automatic
        #     vertical deck drop walls and razor-sharp Option B WaterClip leg-clipping!
        hamada_res_ab = _find_ab_by_prefix(
            ab_win_root / "arts" / "maps" / "map_hamada",
            "res.efc216.ab",
            "res.",
        )
        hamada_shader_ab = _find_ab_by_prefix(
            ab_win_root / "shaders",
            "standardflowsand.611f66.ab",
            "standardflowsand",
        )
        core_shaders_ab = _find_ab_by_prefix(
            ab_win_root,
            "[uc]shaders.c32628.ab",
            "[uc]shaders",
        )
        if hamada_res_ab is None or not hamada_res_ab.is_file():
            raise FileNotFoundError(
                f"Missing official EP-2 quicksand bundle under {ab_win_root / 'arts' / 'maps' / 'map_hamada'}"
            )
        quicksand_deps = [str(p.resolve()) for p in (hamada_shader_ab, core_shaders_ab) if p is not None and p.is_file()]
        quicksand_surface = {
            "bundle_path": str(hamada_res_ab.resolve()),
            "asset_name": "dyn/arts/maps/map_hamada/res/materials/mt_hamada_background.mat",
            "dep_bundles": quicksand_deps,
            "blend_mode": "opaque",
            "render_queue": 2000,
            "uv_scale": [0.35, 0.35],
            "allow_null_main_tex": True,
        }

        # 2i. Stairs & Passable Highland (tile_stairs / tile_passable_wall) from act23side_08 WB-8
        #     GAP-4 exact Z math: tile_stairs has _heightOffset=+0.20 (top_z=-0.20) -> z_offset=-0.256
        #     places S_outworld_louti_33 at exact vanilla world Z [-0.456, +0.020] (hide_base_cell=True
        #     so no flat -0.20 slab cuts diagonally through the stairs!). tile_passable_wall has
        #     _heightOffset=+0.40 (top_z=-0.40) -> z_offset=-0.017 places S_playground_high01 at exact [-0.417, +0.060]!
        stairs_m1 = imp.import_tile_mesh_from_prop("act23side", "s_outworld_louti_6976a1791c", xy_fit=0.0, z_offset=-0.256)
        stairs_m1["keep_base_plateau"] = False
        stairs_m2 = imp.import_tile_mesh_from_prop("act23side", "s_outworld_louti_95b4948018", xy_fit=0.0, z_offset=-0.230)
        stairs_m2["keep_base_plateau"] = False
        stairs_meshes = [stairs_m1, stairs_m2]
        passable_wall_meshes = [
            imp.import_tile_mesh_from_brush("act23side", "s_playground_high_f4112bdff7", z_offset=-0.017),
            imp.import_tile_mesh_from_brush("act23side", "s_playground_high_11d4565ec3", z_offset=-0.017),
            imp.import_tile_mesh_from_brush("act23side", "s_playground_high_6d6590e7de", z_offset=-0.017),
        ]

        # 2j. 600m Buoyancy Floating Deck (tile_balloon / tile_balloon_fbd) STRICTLY from
        #     act47side_08 (UR-8, standalone=True — exact 19/19 S_playground_high73/72/74 &
        #     S_outworld_cube57 _graphic meshes from UR-8 internal sharedAssets!).
        #     Optional when user only has base PC 2.8.01 StreamingAssets without historical ABs.
        has_act47side_08 = find_stage_scene_ab("act47side_08") is not None
        if has_act47side_08:
            balloon_m1, balloon_ab, balloon_go1 = imp.import_tile_mesh_from_donor(
                "act47side_08",
                "s_playground_high_78f4954ff1",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.0551,
            )
            balloon_m2, _, _ = imp.import_tile_mesh_from_donor(
                "act47side_08",
                "s_playground_high_eae3189be7",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.0551,
            )
            balloon_m3, _, _ = imp.import_tile_mesh_from_donor(
                "act47side_08",
                "s_playground_high_cd4ded6a55",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.0551,
            )
            balloon_fbd_m1, _, balloon_fbd_go = imp.import_tile_mesh_from_donor(
                "act47side_08",
                "s_outworld_cube_f0d5edaafd",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.0694,
            )
            balloon_fbd_m2, _, _ = imp.import_tile_mesh_from_donor(
                "act47side_08",
                "s_playground_high_eb30ecfccf",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.0551,
            )
        else:
            skipped_historical_tiles.extend(["tile_balloon", "tile_balloon_fbd"])

        # 2k. Destructible Wooden Walkway Shaft (tile_woodrd) STRICTLY from act26side_02
        #     (HE-2 — ZERO act12side!). DynamicBuffWoodrdTile spawns native wooden deck
        #     map_lhw_trap_0315_mod_01 when dynamic=1..8 and vanishes into a hole when 0,
        #     revealing verbatim 1.6m recessed stone chasm shaft S_Outworld_trap_20!
        woodrd_shaft, woodrd_ab, woodrd_go = imp.import_tile_mesh_from_donor(
            "act26side_02",
            "s_outworld_trap_f0bba97aae",
            standalone=True,
            xy_fit=0.0,
            z_offset=-0.013,
            cast_shadows=False,
            keep_base_plateau=False,
        )

        # 2l. Benchmark #14: Leithanien Magic Circuit (tile_magic_circle / tile_magic_circle_h)
        #     strictly from act18side_ex07 (S_playground_type2_418) & act18side_05 (S_playground_highground_110)
        mc_road_m, mc_road_ab, mc_road_go = imp.import_tile_mesh_from_donor(
            "act18side_ex07",
            "s_playground_type_675a237cda",
            xy_fit=0.0,
            z_offset=0.0199,
        )
        mc_high_m, mc_high_ab, mc_high_go = imp.import_tile_mesh_from_donor(
            "act18side_05",
            "s_playground_highground_0a5c56eec4",
            xy_fit=0.0,
            z_offset=0.02,
        )

        # 2m. Benchmark #16: Trench Warfare (tile_trench) strictly from act55side_04
        #     (13/13 cells S_playground_trench_43 / 79, z_offset=-0.3704/-0.356 matching
        #     UpdateTileHeight m_baseHeight=-0.40 -> world rim +0.030, floor +0.454!).
        trench_m1, trench_ab, trench_go1 = imp.import_tile_mesh_from_donor(
            "act55side_04",
            "s_playground_trench_78ce378dce",
            xy_fit=0.0,
            z_offset=-0.3704,
            cast_shadows=True,
            keep_base_plateau=False,
        )
        trench_m2, _, trench_go2 = imp.import_tile_mesh_from_donor(
            "act55side_04",
            "s_playground_trench_84554679d4",
            xy_fit=0.0,
            z_offset=-0.356,
            cast_shadows=True,
            keep_base_plateau=False,
        )

        # 2n. Benchmark #17: Babel Paired Chain Links (tile_merope / tile_rarope) strictly
        #     from act33side_04 (4/4 S_playground_cableway_247 & 2/2 S_playground_cableway_high_192).
        merope_m, babel_ab, merope_go = imp.import_tile_mesh_from_donor(
            "act33side_04",
            "s_playground_cableway_90ad9b449b",
            xy_fit=0.0,
            z_offset=0.0307,
        )
        rarope_m, _, rarope_go = imp.import_tile_mesh_from_donor(
            "act33side_04",
            "s_playground_cableway_high_dd1f648f2d",
            xy_fit=0.0,
            z_offset=-0.3775,
        )

        # 2o. Benchmark #18 FIX: act41side Foliage Carpet (tile_ftplant_road / tile_ftplant_roadf /
        #     tile_ftplant_wall) — SOLID mossy stone base tiles (S_playground_Low_2695/2624 /
        #     S_playground_high_169) WITH 3D green vine border S_playground_ftplant_* mounted as
        #     overlay_mesh ON TOP (eliminates hollow-vine black-void bug reported on #18!).
        ftplant_base_road1, ftplant_ex01_ab, ftplant_base_road_go = imp.import_tile_mesh_from_donor(
            "act41side_ex01",
            "s_playground_low_28a76b1c5e",
            xy_fit=0.0,
            z_offset=0.0,
        )
        ftplant_base_road2, _, _ = imp.import_tile_mesh_from_donor(
            "act41side_ex01",
            "s_playground_low_1f72d56b5d",
            xy_fit=0.0,
            z_offset=0.0,
        )
        ftplant_vine_road_ov, _, ftplant_buildable_go = imp.import_overlay_mesh_from_donor(
            "act41side_ex01",
            "s_playground_ftplant_620cc7b93a",
            xy_fit=0.0,
            z_offset=0.043,
            cast_shadows=False,
        )
        ftplant_base_roadf1, ftplant_ab, ftplant_roadf_base_go = imp.import_tile_mesh_from_donor(
            "act41side_07",
            "s_playground_low_28a76b1c5e",
            xy_fit=0.0,
            z_offset=0.0,
        )
        ftplant_base_roadf2, _, _ = imp.import_tile_mesh_from_donor(
            "act41side_07",
            "s_playground_low_1f72d56b5d",
            xy_fit=0.0,
            z_offset=0.0,
        )
        ftplant_vine_roadf_ov, _, ftplant_road_go = imp.import_overlay_mesh_from_donor(
            "act41side_07",
            "s_playground_ftplant_620cc7b93a",
            xy_fit=0.0,
            z_offset=0.043,
            cast_shadows=False,
        )
        ftplant_base_wall, _, ftplant_wall_base_go = imp.import_tile_mesh_from_donor(
            "act41side_07",
            "s_playground_high_b022221dca",
            xy_fit=0.0,
            z_offset=0.0,
        )
        ftplant_vine_wall_ov, _, ftplant_wall_go = imp.import_overlay_mesh_from_donor(
            "act41side_07",
            "s_playground_ftplant_28b944fd7f",
            xy_fit=0.0,
            z_offset=0.13,
            cast_shadows=False,
        )

        # 2p. Benchmark #27: sandbox_1 Oasis Puddle (tile_puddle) strictly from sandbox1_10
        #     (36/36 cells S_Ground_tiles_wilds_shuiwa40/84 recessed 3D oasis basin!).
        puddle_m1, puddle_ab, puddle_go1 = imp.import_tile_mesh_from_donor(
            "sandbox1_10",
            "s_ground_tiles_wilds_shuiwa_4456891338",
            xy_fit=0.0,
            z_offset=0.0662,
            cast_shadows=False,
            keep_base_plateau=False,
        )
        puddle_m2, _, puddle_go2 = imp.import_tile_mesh_from_donor(
            "sandbox1_10",
            "s_ground_tiles_wilds_shuiwa_cb01639da6",
            xy_fit=0.0,
            z_offset=0.0662,
            cast_shadows=False,
            keep_base_plateau=False,
        )

        # 2q. Benchmark #26: act52side Alchemy Bricks (tile_alchemy_road / tile_alchemy_wall)
        #     strictly from act52side_08 (standalone=True): solid stone tile + golden
        #     alchemical circle S_patch_high_12 overlay!
        has_act52side_08 = find_stage_scene_ab("act52side_08") is not None
        if has_act52side_08:
            alch_road_base, alch_ab, alch_road_go = imp.import_tile_mesh_from_donor(
                "act52side_08",
                "s_playground_ground_30d6d89462",
                standalone=True,
                xy_fit=0.0,
                z_offset=0.0203,
            )
            alch_wall_base, _, alch_wall_go = imp.import_tile_mesh_from_donor(
                "act52side_08",
                "s_playground_highground_81bfde2883",
                standalone=True,
                xy_fit=0.0,
                z_offset=0.0,
            )
            alch_rune_ov, _, alch_rune_go = imp.import_overlay_mesh_from_donor(
                "act52side_08",
                "s_patch_high_a958b3ac08",
                standalone=True,
                xy_fit=0.84,
                z_offset=-0.010,
                cast_shadows=False,
            )
        else:
            skipped_historical_tiles.extend(["tile_alchemy_road", "tile_alchemy_wall"])

        # 2r. Benchmark #26/#27 Fallback: act53side Rabbit-Hole Burrows (tile_rabbithole_in_1 /
        #     out_1 / out_2) strictly from act53side_08 (standalone=True — 4/4, 3/3, 2/2!).
        has_act53side_08 = find_stage_scene_ab("act53side_08") is not None
        if has_act53side_08:
            rabbit_in_m, rabbit_ab, rabbit_in_go = imp.import_tile_mesh_from_donor(
                "act53side_08",
                "s_outworld_entranceb_237d1b95f1",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.055,
                cast_shadows=False,
                keep_base_plateau=False,
            )
            rabbit_out1_m, _, rabbit_out1_go = imp.import_tile_mesh_from_donor(
                "act53side_08",
                "s_playground_holeb_71c750225d",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.077,
                cast_shadows=False,
                keep_base_plateau=False,
            )
            rabbit_out2_m, _, rabbit_out2_go = imp.import_tile_mesh_from_donor(
                "act53side_08",
                "s_outworld_holea_87ee8e1e38",
                standalone=True,
                xy_fit=0.0,
                z_offset=-0.058,
                cast_shadows=False,
                keep_base_plateau=False,
            )
        else:
            skipped_historical_tiles.extend(["tile_rabbithole_in_1", "tile_rabbithole_out_1", "tile_rabbithole_out_2"])

        # 2s. Benchmark #28: act48side / camp_r_34 Ornate Carved Mossy Quatrefoil Fountain Basin
        #     (tile_act48side strictly from camp_r_34 13/13 S_outworld_pool266/269, sz=[0.974,0.974,0.65],
        #     vanilla world Z=[-0.630, +0.020], vanilla S_outworld_poolwater Z=-0.5311).
        #     On HIGHLAND top_z=-0.40, z_offset=-0.23 seats the mossy carved stone rim at exact Z=-0.630,
        #     pedestal base flush on lowland road at Z=+0.020, and recessed basin interior [-0.489..-0.131]
        #     with hide_base_cell=True so campaign:MT_MinosGarden_poolwater at surface_z=-0.53 sits
        #     0.10 units recessed INSIDE the stone rim!
        fountain_m, fountain_ab, fountain_go = imp.import_tile_mesh_from_donor(
            "camp_r_34",
            "s_outworld_pool_7e7dbd83f0",
            standalone=True,
            xy_fit=1.0,
            z_offset=-0.23,
            cast_shadows=True,
            keep_base_plateau=False,
        )

        # 2t. Benchmark #34 Fallback / General: act3d0 Volcanic Eruption Vent (tile_volspread)
        #     strictly from act3d0_08 (1/1 exact cell (2,6) S_playground_small_volcano,
        #     sz=[1.0, 1.003, 0.45], world Z=[-0.383, +0.067] -> z_offset=0.017 flush on HIGHLAND
        #     so native tile_volcano_02 magma eruption particles sit cleanly on the crater rim!).
        volspread_m = imp.import_tile_mesh_from_brush(
            "act3d0_08",
            "s_playground_small_volcano_63128ea7ae",
            xy_fit=0.0,
            z_offset=0.017,
        )
        volspread_ab = imp.pack_source_ab("act3d0_08")

        # 2u. Benchmark #35: act12d0 Gavial Jungle Tree-Stump Highland Platform (tile_wooden_wall)
        #     strictly from act12d0_02 (2/2 exact cells (3,4),(3,7) treebase, sz=[1.045,0.97,0.386],
        #     vanilla world Z=[-0.366, +0.020] -> z_offset=0.034 on HIGHLAND top_z=-0.40!).
        wooden_wall_m, wooden_wall_ab, wooden_wall_go = imp.import_tile_mesh_from_donor(
            "act12d0_02",
            "treebase_5e606ff862",
            standalone=True,
            xy_fit=0.0,
            z_offset=0.034,
            cast_shadows=True,
            keep_base_plateau=False,
        )

        def _ice_corner_rule(
            mesh_spec: dict[str, Any],
            go_name: str,
            vcells: list[list[int]],
            desc: str,
        ) -> dict[str, Any]:
            return {
                "source_theme": "act14side",
                "source_stage": "act14side_06",
                "source_ab": icetur_ab,
                "source_go": go_name,
                "verified_tile_cells": vcells,
                "visual_kind": "mesh_3d",
                "description": desc,
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [mesh_spec],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": True,
                    "rotation_deg": 0.0,
                },
            }

        b_class_3d_fallbacks: dict[str, dict[str, Any]] = {
            "tile_volcano": {
                "source_theme": "main_04-06",
                "source_stage": "main_04-06",
                "source_ab": volcano_ab,
                "source_go": volcano_go,
                "verified_tile_cells": [[3, 8], [4, 7], [4, 8]],
                "visual_kind": "mesh_3d",
                "keep_top_z_flush": True,
                "native_effect_prefab": "map_eruption_02",
                "description": "Verbatim official dark charred volcanic magma-cracked basalt grate tile (main_04-06 S_playground_fire5, z_offset=0.004 flush under native map_eruption_02 vent VFX).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [volcano_mesh],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_telin": {
                "source_theme": "act12d0_ex04",
                "source_stage": "act12d0_ex04",
                "source_ab": telin_ab,
                "source_go": telin_go,
                "verified_tile_cells": [[6, 1]],
                "visual_kind": "mesh_3d",
                "keep_theme_base_tile": True,
                "description": "Verbatim official Arknights glowing yellow-gold portal IN entrance arrow (act12d0_ex04 S_common_nopass_092 + TX_jungle_common_A/E).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "overlay_mesh": telin_ov,
                    "hide_base_surface": False,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_telout": {
                "source_theme": "act12d0_ex04",
                "source_stage": "act12d0_ex04",
                "source_ab": telout_ab,
                "source_go": telout_go,
                "verified_tile_cells": [[6, 10]],
                "visual_kind": "mesh_3d",
                "keep_theme_base_tile": True,
                "description": "Verbatim official Arknights glowing yellow-gold portal OUT exit arrow (act12d0_ex04 S_common_nopass_093 + TX_jungle_common_A/E).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "overlay_mesh": telout_ov,
                    "hide_base_surface": False,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_grvtybtn": {
                "source_theme": "act25side",
                "source_stage": "act25side_08",
                "source_ab": imp.pack_source_ab("act25side"),
                "source_go": "S_outworld_anniu01_08 + S_playground_button_up2 + S_patch86_up3",
                "verified_tile_cells": [[3, 2], [4, 2]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim official 3-part 3D Lone Trail Rhine Lab gravity pressure plate (act25side_08 steel bezel + glowing 3D button + UP ATTITUDE SWITCH label).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [grvty_bezel],
                    "overlay_mesh": grvty_label_ov,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
                "overlay_prop": grvty_button_prop,
            },
            "tile_icestr": {
                "source_theme": "act14side",
                "source_stage": "act14side_01",
                "source_ab": imp.pack_source_ab("act14side"),
                "source_go": "S_playground_icegird*",
                "verified_tile_cells": [[1, 1], [1, 2], [1, 3], [1, 7], [1, 8], [3, 1]],
                "visual_kind": "mesh_3d",
                "description": "Straight translucent Kjerag glacial ice slide tile (act14side_01 BI-1).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": copy.deepcopy(ice_variants),
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": True,
                    "rotation_deg": 0.0,
                },
            },
            "tile_icetur_lb": _ice_corner_rule(
                icetur_lb_m,
                icetur_lb_go,
                [[1, 5], [2, 4], [3, 3]],
                "Verbatim sculpted 3D glacial ice corner ramp — left-bottom (act14side_06 S_playground_icegird502).",
            ),
            "tile_icetur_lt": _ice_corner_rule(
                icetur_lt_m,
                icetur_lt_go,
                [[2, 7], [3, 8]],
                "Verbatim sculpted 3D glacial ice corner ramp — left-top (act14side_06 S_playground_icegird506).",
            ),
            "tile_icetur_rb": _ice_corner_rule(
                icetur_rb_m,
                icetur_rb_go,
                [[1, 7], [2, 8], [3, 9]],
                "Verbatim sculpted 3D glacial ice corner ramp — right-bottom (act14side_06 S_playground_icegird505).",
            ),
            "tile_icetur_rt": _ice_corner_rule(
                icetur_rt_m,
                icetur_rt_go,
                [[2, 5], [3, 4]],
                "Verbatim sculpted 3D glacial ice corner ramp — right-top (act14side_06 S_playground_icegird500).",
            ),
            "tile_reed": {
                "source_theme": "act22side",
                "source_stage": "act22side_01",
                "source_ab": reed_ab,
                "source_go": f"{reed_base_go} + {reed_p176_go}/{reed_p221_go}/{reed_p222_go}",
                "verified_tile_cells": [[1, 3], [2, 3], [3, 4], [4, 2], [4, 3], [4, 4]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim FC-1 melee reedbed tile (act22side_01 S_playground_type230 marsh soil + tall silvery-white 3D S_Outworld_reeds176/2_21/2_22 plumes at RQ=2450 cutout ZWrite=1 _Cull=0).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [reed_base_road],
                    "overlay_mesh": reed_plume_176,
                    "overlay_mesh_variants": [reed_plume_176, reed_plume_2_21, reed_plume_2_22],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_reedf": {
                "source_theme": "act22side",
                "source_stage": "act22side_01",
                "source_ab": reed_ab,
                "source_go": f"{reed_fbd_base_go} + {reed_p221_go}/{reed_p222_go}",
                "verified_tile_cells": [[3, 5], [4, 5], [4, 6], [4, 7]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim FC-1 unbuildable lowland reedbed tile (act22side_01 ht=LOWLAND bt=NONE; S_playground_type237 + tall silvery-white 3D S_Outworld_reeds2_21/22 plumes at RQ=2450 cutout ZWrite=1 _Cull=0; burning VFX is dynamic via ReedTile).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [reed_base_fbd],
                    "overlay_mesh": reed_plume_2_21,
                    "overlay_mesh_variants": [reed_plume_2_21, reed_plume_2_22],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_reedw": {
                "source_theme": "act22side",
                "source_stage": "act22side_01",
                "source_ab": reed_ab,
                "source_go": f"{reed_high_base_go} + {reed_p169_go}/{reed_p179_go}",
                "verified_tile_cells": [[1, 4], [1, 5], [3, 3]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim FC-1 highland ranged reedbed tile (act22side_01 ht=HIGHLAND bt=RANGED; S_playground_high56 + tall silvery-white 3D S_Outworld_reeds169/179 plumes at RQ=2450 cutout ZWrite=1 _Cull=0).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [reed_base_high],
                    "overlay_mesh": reed_plume_169,
                    "overlay_mesh_variants": [reed_plume_169, reed_plume_179],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_grass": {
                "source_theme": "act12d0_ex04",
                "source_stage": "act12d0_ex04",
                "source_ab": grass_ab,
                "source_go": grass_go,
                "verified_tile_cells": [[3, 1], [3, 6], [3, 8], [3, 10], [4, 1], [4, 10]],
                "visual_kind": "mesh_3d",
                "keep_theme_base_tile": True,
                "description": "Verbatim official 3D multi-blade lush grass tuft (act12d0_ex04 S_Grass_14_087 + T_jungle_plants) mounted cleanly on active theme ground.",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "overlay_mesh": grass_ov,
                    "hide_base_surface": False,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_fence": {
                "source_theme": "act16side",
                "source_stage": "act16side_02",
                "source_ab": imp.pack_source_ab("act16side"),
                "source_go": "S_playground_lowg212 + S_outworld_LowW9",
                "verified_tile_cells": [[3, 4], [5, 4]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim GA-2 melee-deployable low barrier tile (act16side_02 S_playground_lowg212 + coordinate-verified S_outworld_LowW9 low fence rim).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [fence_tile_ga2],
                    "overlay_mesh": fence_curb_ga2,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_fence_bound": {
                "source_theme": "act40side",
                "source_stage": "act40side_09",
                "source_ab": imp.pack_source_ab("act40side"),
                "source_go": "S_playground_low*",
                "verified_tile_cells": [[6, 11]],
                "visual_kind": "mesh_3d",
                "description": "Courtyard boundary fence tile (act40side_09 OR-9).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [fence_bound_or9],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_quicksand": {
                "source_theme": "act39side",
                "source_stage": "act39side_02",
                "source_ab": _ab_rel_str(hamada_res_ab),
                "source_go": "S_outworld_ground1 (MT_hamada_background)",
                "verified_tile_cells": [[1, 4], [1, 5], [1, 6], [1, 7], [1, 8]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim EP-2 recessed pale-creamy-white flowing salt-desert quicksand trench (act39side_02 MT_hamada_background / Torappu/Scene/StandardFlowSand at surface_z_offset=+0.40, world_uv=True, matching Option B WaterClip).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "surface": quicksand_surface,
                    "surface_z_offset": 0.40,
                    "world_uv": True,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_hole": {
                "source_theme": "act31side",
                "source_stage": "act31side_08",
                "source_ab": imp.pack_source_ab("act31side"),
                "source_go": "S_outworld_groundhole_12",
                "verified_tile_cells": [[1, 9], [2, 9], [3, 9], [4, 9], [5, 9], [7, 12]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim official 3D sunlit recessed architectural concrete pit shaft with rim & interior louver walls (act31side_08 HS-8 S_outworld_groundhole_12).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [hole_shaft],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            },
            "tile_stairs": {
                "source_theme": "act23side",
                "source_stage": "act23side_08",
                "source_ab": imp.pack_source_ab("act23side"),
                "source_go": "S_outworld_louti_33",
                "verified_tile_cells": [[4, 7], [6, 9]],
                "visual_kind": "mesh_3d",
                "description": "3D stepped stone stairway connecting lowland and passable highland (act23side_08 WB-8; z_offset=-0.256 aligned to GAP-4 _heightOffset=0.20, hide_base_cell=True).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": stairs_meshes,
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            },
            "tile_passable_wall": {
                "source_theme": "act23side",
                "source_stage": "act23side_08",
                "source_ab": imp.pack_source_ab("act23side"),
                "source_go": "S_playground_high01_186",
                "verified_tile_cells": [[2, 7], [2, 8], [2, 9], [3, 7], [3, 9], [4, 5]],
                "visual_kind": "mesh_3d",
                "description": "3D Yumen elevated passable walkway / fortress wall (act23side_08 WB-8; ht=LOWLAND bt=RANGED elevated via GAP-4 _heightOffset=0.40, z_offset=-0.017).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": passable_wall_meshes,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_woodrd": {
                "source_theme": "act26side",
                "source_stage": "act26side_02",
                "source_ab": woodrd_ab,
                "source_go": woodrd_go,
                "verified_tile_cells": [[2, 4], [4, 3], [4, 4], [4, 5]],
                "visual_kind": "mesh_3d",
                "native_effect_prefab": "map_lhw_trap_0315_mod_01",
                "description": "Verbatim HE-2 destructible wooden walkway chasm shaft (act26side_02 S_Outworld_trap_20, hide_base_cell=True underneath native DynamicBuffWoodrdTile map_lhw_trap_0315_mod_01 bridge when dynamic=1..8 and open pit when dynamic=0).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [woodrd_shaft],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            },
            "tile_magic_circle": {
                "source_theme": "act18side",
                "source_stage": "act18side_ex07",
                "source_ab": mc_road_ab,
                "source_go": mc_road_go,
                "verified_tile_cells": [[6, 5]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim Leithanien Magic Circuit lowland flux node tile (act18side_ex07 S_playground_type2_418).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [mc_road_m],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_magic_circle_h": {
                "source_theme": "act18side",
                "source_stage": "act18side_05",
                "source_ab": mc_high_ab,
                "source_go": mc_high_go,
                "verified_tile_cells": [[4, 1]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim Leithanien Magic Circuit highland flux node tile (act18side_05 S_playground_highground_110).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [mc_high_m],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_trench": {
                "source_theme": "act55side_08",
                "source_stage": "act55side_04",
                "source_ab": trench_ab,
                "source_go": f"{trench_go1} / {trench_go2}",
                "verified_tile_cells": [[1, 1], [1, 2], [1, 3], [1, 4], [1, 5], [2, 5]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim recessed concrete defensive trench fortification (act55side_04 13/13 S_playground_trench_43/79 aligned to UpdateTileHeight m_baseHeight=-0.40).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [trench_m1, trench_m2],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            },
            "tile_merope": {
                "source_theme": "act33side_08",
                "source_stage": "act33side_04",
                "source_ab": babel_ab,
                "source_go": merope_go,
                "verified_tile_cells": [[2, 1], [2, 5], [2, 7], [5, 4]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim Babel melee chain-anchor cableway tile (act33side_04 4/4 S_playground_cableway_247).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [merope_m],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_rarope": {
                "source_theme": "act33side_08",
                "source_stage": "act33side_04",
                "source_ab": babel_ab,
                "source_go": rarope_go,
                "verified_tile_cells": [[4, 4], [4, 7]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim Babel highland ranged chain-anchor cableway pylon (act33side_04 2/2 S_playground_cableway_high_192).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [rarope_m],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_ftplant_road": {
                "source_theme": "act41side",
                "source_stage": "act41side_ex01",
                "source_ab": ftplant_ex01_ab,
                "source_go": f"{ftplant_base_road_go} + {ftplant_buildable_go}",
                "verified_tile_cells": [[1, 10], [2, 2], [2, 10], [3, 2], [3, 10], [4, 2]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim Tara deployable melee foliage carpet tile (act41side_ex01 18/18 solid mossy stone floor S_playground_Low + 3D green vine border overlay S_playground_ftplant_92).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [ftplant_base_road1, ftplant_base_road2],
                    "overlay_mesh": ftplant_vine_road_ov,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_ftplant_roadf": {
                "source_theme": "act41side",
                "source_stage": "act41side_07",
                "source_ab": ftplant_ab,
                "source_go": f"{ftplant_roadf_base_go} + {ftplant_road_go}",
                "verified_tile_cells": [[2, 1], [2, 2], [2, 3], [2, 4], [2, 5], [2, 6]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim Tara unbuildable lowland foliage carpet tile (act41side_07 10/10 solid mossy stone floor S_playground_Low + 3D green vine border overlay S_playground_ftplant_76).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [ftplant_base_roadf1, ftplant_base_roadf2],
                    "overlay_mesh": ftplant_vine_roadf_ov,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_ftplant_wall": {
                "source_theme": "act41side",
                "source_stage": "act41side_07",
                "source_ab": ftplant_ab,
                "source_go": f"{ftplant_wall_base_go} + {ftplant_wall_go}",
                "verified_tile_cells": [[3, 10]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim Tara highland foliage carpet tile (act41side_07 solid carved stone highland S_playground_high_169 + 3D vine border overlay S_playground_ftplant_85).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [ftplant_base_wall],
                    "overlay_mesh": ftplant_vine_wall_ov,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_puddle": {
                "source_theme": "sandbox_1",
                "source_stage": "sandbox1_10",
                "source_ab": puddle_ab,
                "source_go": f"{puddle_go1} / {puddle_go2}",
                "verified_tile_cells": [[6, 6], [6, 7], [6, 8], [6, 9], [6, 10], [7, 6]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim sandbox_1 recessed 3D desert oasis puddle basin (sandbox1_10 36/36 S_Ground_tiles_wilds_shuiwa40/84).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "ALL",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [puddle_m1, puddle_m2],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            },
            "tile_act48side": {
                "source_theme": "campaign",
                "source_stage": "camp_r_34",
                "source_ab": fountain_ab,
                "source_go": fountain_go,
                "verified_tile_cells": [[1, 1], [1, 3], [2, 6], [2, 8], [4, 4], [4, 7]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act48side / camp_r_34 carved mossy marble quatrefoil fountain basin (13/13 S_outworld_pool266/269, rim Z=-0.630, pedestal base Z=+0.020, hollow interior for recessed surface_z=-0.53 water).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [fountain_m],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            },
            "tile_volspread": {
                "source_theme": "act3d0_08",
                "source_stage": "a003_08",
                "source_ab": volspread_ab,
                "source_go": "S_playground_small_volcano",
                "verified_tile_cells": [[2, 6]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act3d0_08 volcanic eruption crater (a003_08 1/1 S_playground_small_volcano, Z-flush for native tile_volcano_02 magma burst).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [volspread_m],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            },
            "tile_wooden_wall": {
                "source_theme": "act12d0",
                "source_stage": "act12d0_02",
                "source_ab": wooden_wall_ab,
                "source_go": wooden_wall_go,
                "verified_tile_cells": [[3, 4], [3, 7]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act12d0 Gavial jungle carved wooden tree-stump highland platform (act12d0_02 2/2 treebase, Z=[-0.366, +0.020]).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [wooden_wall_m],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            },
        }

        if has_act47side_08:
            b_class_3d_fallbacks["tile_balloon"] = {
                "source_theme": "act47side",
                "source_stage": "act47side_08",
                "source_ab": balloon_ab,
                "source_go": f"{balloon_go1} (19/19 UR-8 _graphic decks)",
                "verified_tile_cells": [[2, 5], [2, 7], [3, 4], [3, 5], [3, 6], [3, 7]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim 600m buoyancy floating deck tile — deployable buoyant platform (act47side_08 UR-8 S_playground_high73/72/74).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "ALL",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [balloon_m1, balloon_m2, balloon_m3],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            }
            b_class_3d_fallbacks["tile_balloon_fbd"] = {
                "source_theme": "act47side",
                "source_stage": "act47side_08",
                "source_ab": balloon_ab,
                "source_go": f"{balloon_fbd_go} / S_playground_high86",
                "verified_tile_cells": [[2, 4], [2, 6], [2, 8], [4, 1], [5, 4], [6, 1]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim 600m buoyancy floating deck tile — non-deployable airframe block (act47side_08 UR-8 S_outworld_cube57 / S_playground_high86).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [balloon_fbd_m1, balloon_fbd_m2],
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            }
        if has_act52side_08:
            b_class_3d_fallbacks["tile_alchemy_road"] = {
                "source_theme": "act52side",
                "source_stage": "act52side_08",
                "source_ab": alch_ab,
                "source_go": f"{alch_road_go} + {alch_rune_go}",
                "verified_tile_cells": [[2, 1], [2, 2], [2, 4], [2, 7], [4, 1]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act52side lowland alchemy brick (act52side_08 S_playground_ground03_86 + golden alchemical transmutation emblem S_patch_high_12).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [alch_road_base],
                    "overlay_mesh": alch_rune_ov,
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            }
            b_class_3d_fallbacks["tile_alchemy_wall"] = {
                "source_theme": "act52side",
                "source_stage": "act52side_08",
                "source_ab": alch_ab,
                "source_go": f"{alch_wall_go} + {alch_rune_go}",
                "verified_tile_cells": [[2, 1], [2, 2], [2, 4], [2, 7], [4, 1]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act52side highland alchemy brick (act52side_08 S_playground_highground01_05 + golden alchemical transmutation emblem S_patch_high_12).",
                "default_height_type": "HIGHLAND",
                "default_buildable_type": "RANGED",
                "default_passable_mask": "FLY_ONLY",
                "rule": {
                    "mesh_variants": [alch_wall_base],
                    "overlay_mesh": copy.deepcopy(alch_rune_ov),
                    "hide_base_surface": True,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                },
            }
        if has_act53side_08:
            b_class_3d_fallbacks["tile_rabbithole_in_1"] = {
                "source_theme": "act53side_08",
                "source_stage": "act53side_08",
                "source_ab": rabbit_ab,
                "source_go": rabbit_in_go,
                "verified_tile_cells": [[1, 3], [1, 7], [6, 7], [7, 1]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act53side 3D recessed rabbit-hole burrow entrance (act53side_08 4/4 S_outworld_EntranceB2).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [rabbit_in_m],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            }
            b_class_3d_fallbacks["tile_rabbithole_out_1"] = {
                "source_theme": "act53side_08",
                "source_stage": "act53side_08",
                "source_ab": rabbit_ab,
                "source_go": rabbit_out1_go,
                "verified_tile_cells": [[4, 1], [4, 9], [7, 5]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act53side 3D recessed rabbit-hole burrow exit (act53side_08 3/3 S_playground_holeB1).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "MELEE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [rabbit_out1_m],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            }
            b_class_3d_fallbacks["tile_rabbithole_out_2"] = {
                "source_theme": "act53side_08",
                "source_stage": "act53side_08",
                "source_ab": rabbit_ab,
                "source_go": rabbit_out2_go,
                "verified_tile_cells": [[2, 9], [6, 3]],
                "visual_kind": "mesh_3d",
                "description": "Verbatim act53side 3D recessed hidden rabbit-hole burrow exit (act53side_08 2/2 S_outworld_holeA2).",
                "default_height_type": "LOWLAND",
                "default_buildable_type": "NONE",
                "default_passable_mask": "ALL",
                "rule": {
                    "mesh_variants": [rabbit_out2_m],
                    "hide_base_surface": True,
                    "hide_base_cell": True,
                    "skip_outer_skirt": False,
                },
            }

        d_class_traps = _load_verified_traps()

        # Ensure any overlapping A-class flat_decal entries also carry their verbatim overlay_mesh rule
        a_class_out = copy.deepcopy(A_CLASS_NATIVE_EFFECTS)
        for tk, a_ent in a_class_out.items():
            if a_ent.get("visual_kind") == "flat_decal" and tk in flat_decal_fallbacks:
                a_ent["source_ab"] = flat_decal_fallbacks[tk]["source_ab"]
                a_ent["source_go"] = flat_decal_fallbacks[tk]["source_go"]
                a_ent["rule"] = copy.deepcopy(flat_decal_fallbacks[tk]["rule"])

        visual_kind_index: dict[str, str] = {}
        for tk, entry in a_class_out.items():
            visual_kind_index[tk] = entry["visual_kind"]
        for tk in flat_decal_fallbacks:
            visual_kind_index[tk] = "flat_decal"
        for tk in b_class_3d_fallbacks:
            visual_kind_index[tk] = "mesh_3d"

        # Prune any old synthetic decals/ dir or unreferenced assets before writing JSONs
        _prune_stale_assets(out_dir, imp.imported_files)

        catalog = {
            "schema_version": 2,
            "pack_id": "_common_functional",
            "pack_dir": str(out_dir.resolve()),
            "zero_synthetic_assets": True,
            "visual_kind_index": visual_kind_index,
            "flat_decal_fallbacks": flat_decal_fallbacks,
            "b_class_3d_fallbacks": b_class_3d_fallbacks,
            "a_class_native_effects": a_class_out,
            "d_class_traps": d_class_traps,
            "skipped_historical_tiles": skipped_historical_tiles,
            "file_provenance": dict(sorted(imp.file_provenance.items())),
        }

        manifest = {
            "schema_version": 2,
            "pack_id": "_common_functional",
            "is_common_pack": True,
            "zero_synthetic_assets": True,
            "description": "100% verbatim official Arknights functional tile fallbacks (flat_decal / mesh_3d / native_effect) and verified D-class traps.",
            "skipped_historical_tiles": skipped_historical_tiles,
            "stats": {
                "flat_decal_fallbacks": len(flat_decal_fallbacks),
                "b_class_3d_fallbacks": len(b_class_3d_fallbacks),
                "a_class_native_effects": len(a_class_out),
                "d_class_traps": len(d_class_traps),
                "imported_files": len(imp.imported_files),
            },
        }

        (out_dir / "functional_catalog.json").write_text(
            json.dumps(catalog, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        (out_dir / "pack_manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        return catalog
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir)


def verify_common_functional_pack(out_dir: Path = DEFAULT_OUT_DIR) -> list[str]:
    """Verify every asset path, official provenance, zero synthetic assets, and trap ID."""
    from custom_map_kit.builder import CustomMapBuilder

    errors: list[str] = []
    cat_path = out_dir / "functional_catalog.json"
    if not cat_path.is_file():
        return [f"Missing {cat_path}"]
    cat = json.loads(cat_path.read_text(encoding="utf-8"))

    # 0. Strict Zero-Synthetic-Asset Gate: NO legacy decals/ directory or hand-drawn rune_*.png!
    if (out_dir / "decals").exists():
        errors.append("Legacy synthetic decals/ directory still exists under _common_functional/!")
    for leftover in out_dir.rglob("rune_*.png"):
        errors.append(f"Found forbidden synthetic decal file: {leftover}")

    prov = cat.get("file_provenance") or {}
    if not isinstance(prov, dict) or not prov:
        errors.append("Missing file_provenance map in functional_catalog.json")

    # Verify every binary asset on disk is registered in file_provenance and has valid ARKM/PNG header
    for sub in ("tiles", "props", "textures"):
        sdir = out_dir / sub
        if not sdir.is_dir():
            continue
        for f in sorted(sdir.iterdir()):
            if not f.is_file():
                continue
            rel = f"{sub}/{f.name}"
            if rel not in prov or not str(prov[rel]).strip():
                errors.append(f"Asset on disk missing official source_ab provenance: {rel}")
            hdr = f.read_bytes()[:8]
            if f.suffix.lower() == ".png" and hdr != _PNG_MAGIC:
                errors.append(f"Invalid PNG header: {rel}")
            elif f.suffix.lower() == ".arkm" and hdr[:4] != _ARKM_MAGIC:
                errors.append(f"Invalid ARKM header: {rel}")

    def _check_mat(mat: dict[str, Any], ctx: str) -> None:
        for tk in _TEX_KEYS:
            v = mat.get(tk)
            if v and not (out_dir / v).is_file():
                errors.append(f"{ctx}.{tk}: missing file {v}")
        bp = mat.get("bundle_path")
        if bp:
            p_bp = Path(bp) if Path(bp).is_absolute() else (out_dir / bp)
            if not p_bp.is_file():
                errors.append(f"{ctx}.bundle_path: missing bundle {bp}")
        for di, dp in enumerate(mat.get("dep_bundles") or []):
            p_dp = Path(dp) if Path(dp).is_absolute() else (out_dir / dp)
            if not p_dp.is_file():
                errors.append(f"{ctx}.dep_bundles[{di}]: missing bundle {dp}")

    def _check_mesh_spec(ms: dict[str, Any], ctx: str) -> bool:
        mp = ms.get("mesh_path")
        if not mp or not (out_dir / mp).is_file():
            errors.append(f"{ctx}: missing mesh {mp}")
        mat = ms.get("material") or {}
        _check_mat(mat, f"{ctx}.material")
        is_tr = mat.get("blend_mode") == "transparent"
        if is_tr and ms.get("cast_shadows", True):
            errors.append(f"{ctx}: transparent mesh has cast_shadows=True")
        return is_tr

    def _check_same_origin_provenance(entry: dict[str, Any], ctx: str) -> None:
        stage = str(entry.get("source_stage") or "").strip()
        theme = str(entry.get("source_theme") or "").strip()
        src_ab = str(entry.get("source_ab") or "").strip()
        src_go = str(entry.get("source_go") or "").strip()
        vcells = entry.get("verified_tile_cells")
        if not stage:
            errors.append(f"{ctx}: missing source_stage provenance (#218 Rule 1/2)")
        if "+" in stage or "+" in theme:
            errors.append(f"{ctx}: forbidden cross-theme hybrid source_stage={stage!r} / source_theme={theme!r} (#218 Rule 1)")
        if not src_ab:
            errors.append(f"{ctx}: missing official source_ab provenance")
        if not src_go:
            errors.append(f"{ctx}: missing source_go provenance")
        if not isinstance(vcells, list) or not vcells:
            errors.append(f"{ctx}: missing non-empty verified_tile_cells (#218 Rule 2)")

    valid_kinds = {"flat_decal", "mesh_3d", "native_effect"}

    # 1. Verify flat_decal fallbacks (6 verbatim official S_patch overlay_mesh floor runes)
    flat_decals = cat.get("flat_decal_fallbacks") or {}
    expected_decals = (
        "tile_healing",
        "tile_defup",
        "tile_defbreak",
        "tile_bigforce",
        "tile_gazebo",
        "tile_speedup",
    )
    assembled_tks: dict[str, Any] = {}
    for tk in expected_decals:
        if tk not in flat_decals:
            errors.append(f"Missing flat_decal fallback for {tk}")
    for tk, entry in flat_decals.items():
        if entry.get("visual_kind") != "flat_decal":
            errors.append(f"flat_decal.{tk}: visual_kind={entry.get('visual_kind')!r} != 'flat_decal'")
        _check_same_origin_provenance(entry, f"flat_decal.{tk}")
        rule = entry.get("rule") or {}
        assembled_tks[tk] = rule
        ovm = rule.get("overlay_mesh")
        if not isinstance(ovm, dict):
            errors.append(f"flat_decal.{tk}: missing verbatim rule.overlay_mesh")
            continue
        _check_mesh_spec(ovm, f"flat_decal.{tk}.overlay_mesh")

    # 2. Verify B-class 3D fallbacks (29 verbatim official 3D / overlay tiles)
    b_fallbacks = cat.get("b_class_3d_fallbacks") or {}
    expected_b = (
        "tile_volcano",
        "tile_telin",
        "tile_telout",
        "tile_grvtybtn",
        "tile_icestr",
        "tile_icetur_lb",
        "tile_icetur_lt",
        "tile_icetur_rb",
        "tile_icetur_rt",
        "tile_reed",
        "tile_reedf",
        "tile_reedw",
        "tile_grass",
        "tile_fence",
        "tile_fence_bound",
        "tile_quicksand",
        "tile_hole",
        "tile_stairs",
        "tile_passable_wall",
        "tile_balloon",
        "tile_balloon_fbd",
        "tile_woodrd",
        "tile_magic_circle",
        "tile_magic_circle_h",
        "tile_trench",
        "tile_merope",
        "tile_rarope",
        "tile_ftplant_road",
        "tile_ftplant_roadf",
        "tile_ftplant_wall",
        "tile_puddle",
        "tile_alchemy_road",
        "tile_alchemy_wall",
        "tile_rabbithole_in_1",
        "tile_rabbithole_out_1",
        "tile_rabbithole_out_2",
        "tile_act48side",
        "tile_volspread",
        "tile_wooden_wall",
    )
    skipped_hist = set(cat.get("skipped_historical_tiles") or [])
    for tk in expected_b:
        if tk not in b_fallbacks and tk not in skipped_hist:
            errors.append(f"Missing B-class fallback for {tk}")

    for tk, entry in b_fallbacks.items():
        if entry.get("visual_kind") != "mesh_3d":
            errors.append(f"b_class.{tk}: visual_kind={entry.get('visual_kind')!r} != 'mesh_3d'")
        _check_same_origin_provenance(entry, f"b_class.{tk}")
        rule = entry.get("rule") or {}
        assembled_tks[tk] = rule
        has_trans = False
        for vi, vm in enumerate(rule.get("mesh_variants") or []):
            if _check_mesh_spec(vm, f"{tk}.mesh_variants[{vi}]"):
                has_trans = True
        if isinstance(rule.get("overlay_mesh"), dict):
            _check_mesh_spec(rule["overlay_mesh"], f"{tk}.overlay_mesh")
        for vi, ovm in enumerate(rule.get("overlay_mesh_variants") or []):
            if isinstance(ovm, dict):
                _check_mesh_spec(ovm, f"{tk}.overlay_mesh_variants[{vi}]")
        if isinstance(rule.get("surface"), dict):
            _check_mat(rule["surface"], f"{tk}.surface")
            if rule["surface"].get("blend_mode") == "transparent":
                has_trans = True
        if isinstance(rule.get("decal"), dict):
            _check_mat(rule["decal"].get("material") or {}, f"{tk}.decal.material")
        if has_trans and not rule.get("skip_outer_skirt"):
            errors.append(f"{tk}: transparent rule missing skip_outer_skirt=True")
        for ov_k in ("overlay_prop", "alt_overlay_prop"):
            ov = entry.get(ov_k)
            if isinstance(ov, dict):
                if not (out_dir / ov["mesh_path"]).is_file():
                    errors.append(f"{tk}.{ov_k}: missing {ov['mesh_path']}")
                _check_mat(ov.get("material") or {}, f"{tk}.{ov_k}.material")

    # 2b. Verify 3D foliage depth-interleaving & #220 bright silvery-white reed invariants
    for ftk in ("tile_grass", "tile_reed", "tile_reedf", "tile_reedw"):
        frule = (b_fallbacks.get(ftk) or {}).get("rule") or {}
        fov = frule.get("overlay_mesh") or {}
        fmat = fov.get("material") or {}
        if fmat.get("blend_mode") != "cutout" or int(fmat.get("render_queue") or 0) != 2450:
            errors.append(
                f"{ftk}.overlay_mesh.material must be blend_mode='cutout' & render_queue=2450 for Spine depth interleaving, got {fmat.get('blend_mode')!r}/{fmat.get('render_queue')!r}"
            )
        if ftk.startswith("tile_reed"):
            if (b_fallbacks.get(ftk) or {}).get("source_stage") != "act22side_01":
                errors.append(f"{ftk}: must come strictly from act22side_01")
            if float((fmat.get("float_overrides") or {}).get("_Cull", 2.0)) != 0.0:
                errors.append(f"{ftk}: reed overlay_mesh must set float_overrides['_Cull']=0.0 (double-sided)")
            for ovm in [fov, *(frule.get("overlay_mesh_variants") or [])]:
                mp = ovm.get("mesh_path") if isinstance(ovm, dict) else None
                if mp and (out_dir / mp).is_file():
                    hdr_flags = struct.unpack_from("<4sII", (out_dir / mp).read_bytes(), 0)[2]
                    if hdr_flags & 4:
                        errors.append(f"{ftk}: reed ARKM {mp} has COLOR0 flag set (darkens ArkCustom/SceneRealtimeLights!)")

    # 2c. Verify #10 quicksand EP-2 recessed StandardFlowSand & #15 woodrd / #14-#17 invariants
    qs_ent = b_fallbacks.get("tile_quicksand") or {}
    qs_rule = qs_ent.get("rule") or {}
    qs_surf = qs_rule.get("surface") or {}
    if qs_ent.get("source_stage") != "act39side_02":
        errors.append(f"tile_quicksand: must come strictly from act39side_02, got {qs_ent.get('source_stage')!r}")
    if "mt_hamada_background.mat" not in str(qs_surf.get("asset_name") or "").lower():
        errors.append("tile_quicksand: missing verbatim mt_hamada_background.mat asset_name")
    if abs(float(qs_rule.get("surface_z_offset") or 0.0) - 0.40) > 1e-3 or not qs_rule.get("world_uv"):
        errors.append("tile_quicksand: must set surface_z_offset=0.40 and world_uv=True")

    if (b_fallbacks.get("tile_woodrd") or {}).get("source_stage") != "act26side_02":
        errors.append("tile_woodrd: must come strictly from act26side_02")
    if not ((b_fallbacks.get("tile_woodrd") or {}).get("rule") or {}).get("hide_base_cell"):
        errors.append("tile_woodrd: rule must set hide_base_cell=True so broken dynamic=0 reveals chasm")
    if (flat_decals.get("tile_speedup") or {}).get("source_stage") != "act3autochess_m12_sub_01":
        errors.append("tile_speedup: must come strictly from act3autochess_m12_sub_01")
    icetur_meshes = {
        (((b_fallbacks.get(k) or {}).get("rule") or {}).get("mesh_variants") or [{}])[0].get("mesh_path")
        for k in ("tile_icetur_lb", "tile_icetur_lt", "tile_icetur_rb", "tile_icetur_rt")
    }
    if len(icetur_meshes) != 4:
        errors.append(f"tile_icetur_*: expected 4 distinct sculpted corner ramps from act14side_06, got {icetur_meshes}")
    for ftp_k in ("tile_ftplant_road", "tile_ftplant_roadf", "tile_ftplant_wall"):
        ftp_r = (b_fallbacks.get(ftp_k) or {}).get("rule") or {}
        if not ftp_r.get("mesh_variants") or not isinstance(ftp_r.get("overlay_mesh"), dict):
            errors.append(f"{ftp_k}: must have BOTH solid stone mesh_variants AND 3D vine overlay_mesh (#18 fix!)")

    # 3. Verify A-class native effects & visual_kind tags
    a_cls = cat.get("a_class_native_effects") or {}
    for tk in (
        "tile_healing",
        "tile_volcano",
        "tile_infection",
        "tile_corrosion",
        "tile_defup",
        "tile_bigforce",
        "tile_gazebo",
        "tile_smog",
        "tile_rcm_crate",
        "tile_rcm_operator",
    ):
        if tk not in a_cls or not a_cls[tk].get("keep_top_z_flush"):
            errors.append(f"A-class entry missing or keep_top_z_flush!=True: {tk}")
    if (a_cls.get("tile_rcm_operator") or {}).get("visual_kind") != "native_effect":
        errors.append("tile_rcm_operator must be visual_kind='native_effect' (map_character_01)")
    for tk, aentry in a_cls.items():
        if aentry.get("visual_kind") not in valid_kinds:
            errors.append(f"A-class.{tk}: invalid visual_kind {aentry.get('visual_kind')!r}")

    vk_idx = cat.get("visual_kind_index") or {}
    for tk in (*expected_decals, *expected_b):
        if tk in skipped_hist:
            continue
        if vk_idx.get(tk) not in valid_kinds:
            errors.append(f"visual_kind_index missing valid entry for {tk}")

    # 4. Verify D-class traps against live PC client table
    d_traps = cat.get("d_class_traps") or {}
    if not d_traps:
        errors.append("Empty d_class_traps")
    for tid, tinfo in d_traps.items():
        if not tinfo.get("verified_in_live_client"):
            errors.append(f"Trap {tid} not verified in live client")
        tpl = tinfo.get("token_inst_template") or {}
        if (tpl.get("inst") or {}).get("characterKey") != tid:
            errors.append(f"Trap {tid} template characterKey mismatch")

    # 5. Validate assembled tile_key_styles via CustomMapBuilder.validate(check_files=True)
    cfg = {
        "enabled": True,
        "asset_root": str(out_dir.resolve()),
        "tile_key_styles": assembled_tks,
    }
    b = CustomMapBuilder(cfg)
    try:
        warns = b.validate(check_files=True)
    except TypeError:
        warns = b.validate()
    for w in warns:
        errors.append(f"CustomMapBuilder.validate(): {w}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export _common_functional using 100% verbatim official Arknights client assets (ZERO PIL)."
    )
    parser.add_argument("--theme-packs-root", type=Path, default=DEFAULT_THEME_PACKS_ROOT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)

    cat = export_common_functional_pack(
        theme_packs_root=args.theme_packs_root,
        out_dir=args.out_dir,
        workers=max(1, int(args.workers)),
    )
    print(
        f"Exported 100% verbatim official _common_functional to {args.out_dir} | "
        f"flat_decal={len(cat['flat_decal_fallbacks'])}, "
        f"mesh_3d={len(cat['b_class_3d_fallbacks'])}, "
        f"A-class={len(cat['a_class_native_effects'])}, "
        f"D-class traps={len(cat['d_class_traps'])}, "
        f"provenance_files={len(cat['file_provenance'])}"
    )
    if args.verify:
        errs = verify_common_functional_pack(args.out_dir)
        if errs:
            print(f"VERIFICATION FAILED ({len(errs)} errors):", file=sys.stderr)
            for e in errs:
                print("  -", e, file=sys.stderr)
            return 1
        print("VERIFICATION PASSED: _common_functional 100% verbatim official (0 synthetic assets, 0 missing files, 0 warnings)!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
