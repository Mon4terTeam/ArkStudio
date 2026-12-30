#!/usr/bin/env python3
"""从用户本机正版《明日方舟》PC 2.8.01 客户端提取官方配置表 JSON 与 buff_template_data BSON。

完全基于 ArkStudio 内置的 `arkstudio` FlatBuffers 解码器与 `lz4ak_native` 编解码器实现，
无需外部解包工具，严格以只读方式读取 `ARKSTUDIO_CLIENT_DIR`。

用法示例：
    ark-battle/.venv/bin/python ark-battle/tools/extract_client_data.py \\
        --client "$ARKSTUDIO_CLIENT_DIR" \\
        --out ark-battle/state/client_data

提取完成后可设置：
    export ARKSTUDIO_CLIENT_DATA_DIR="$PWD/ark-battle/state/client_data"
    export ARKSTUDIO_BUFF_BSON="$PWD/ark-battle/state/client_data/buff_template_data"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

ARK_BATTLE_ROOT = Path(__file__).resolve().parents[1]
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkstudio.core.client_version import BINARY_PATH, METADATA_PATH  # noqa: E402
from arkstudio.core.pe_identity import pe_image_sha256_bytes  # noqa: E402
from arkstudio.core.runtime_paths import (  # noqa: E402
    CODEC_SOURCE,
    PYTHON_TOOLS,
    STATE,
    resolve_client_dir,
    state_root,
)
from arkstudio.materials.catalog.store import TableReader  # noqa: E402
from arkstudio.materials.formats.table_schema import load_table_schema_from_client  # noqa: E402
from arkstudio.materials.formats.unity_reader import configure_reader  # noqa: E402

# (输出文件名, TextAsset 前缀, IL2CPP 根类型, 是否顶层 Dictionary)
FLATBUFFER_TABLES: dict[str, tuple[str, str, bool]] = {
    "stage_table": ("stage_table.json", "Torappu.StageTable", False),
    "character_table": ("character_table.json", "Torappu.CharacterData", True),
    "skill_table": ("skill_table.json", "Torappu.SkillDataBundle", True),
    "skin_table": ("skin_table.json", "Torappu.SkinTable", False),
    "uniequip_table": ("uniequip_table.json", "Torappu.UniEquipTable", False),
    "battle_equip_table": ("battle_equip_table.json", "Torappu.BattleEquipPack", True),
    "char_patch_table": ("char_patch_table.json", "Torappu.CharPatchData", False),
    "char_meta_table": ("char_meta_table.json", "Torappu.CharMetaTable", False),
    "enemy_database": ("enemy_database.json", "Torappu.EnemyDatabase", False),
    "enemy_handbook_table": ("enemy_handbook_table.json", "Torappu.EnemyHandBookDataGroup", False),
    "buff_table": ("buff_table.json", "Torappu.BuffData", True),
    "favor_table": ("favor_table.json", "Torappu.FavorTable", False),
    "activity_table": ("activity_table.json", "Torappu.ActivityTable", False),
}

RAW_ASSETS = {"buff_template_data"}
_HEX6_RE = re.compile(r"[0-9a-f]{6}$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _collect_anon_assets(
    client_dir: Path,
    unity: Any,
    wanted_bases: set[str],
) -> dict[str, tuple[str, bytes]]:
    """Scan base StreamingAssets and optional PersistentData hotupdate anon/*.bin (hotupdate wins)."""
    anon_dirs = [
        client_dir / "Arknights_Data" / "StreamingAssets" / "AB" / "Windows" / "anon",
        client_dir / "Arknights_Data" / "PersistentData" / "Bundles" / "anon",
    ]
    found: dict[str, tuple[str, bytes]] = {}
    for anon_dir in anon_dirs:
        if not anon_dir.is_dir():
            continue
        for bin_path in sorted(anon_dir.glob("*.bin")):
            try:
                env = unity.load(str(bin_path))
            except Exception:
                continue
            for obj in env.objects:
                if obj.type.name != "TextAsset":
                    continue
                data = obj.read()
                name = str(getattr(data, "m_Name", "") or "")
                base = _HEX6_RE.sub("", name)
                if base not in wanted_bases:
                    continue
                script = data.m_Script
                raw = (
                    script.encode("utf-8", "surrogateescape")
                    if isinstance(script, str)
                    else bytes(script)
                )
                found[base] = (name, raw)
    return found


def extract_client_data(
    client_dir: Path,
    out_dir: Path,
    *,
    tables: list[str] | None = None,
    include_bson: bool = True,
    state: Path = STATE,
) -> dict[str, Any]:
    t0 = time.monotonic()
    client_dir = client_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    binary_path = client_dir / BINARY_PATH
    metadata_path = client_dir / METADATA_PATH
    if not binary_path.is_file() or not metadata_path.is_file():
        raise FileNotFoundError(
            f"客户端目录缺少 {BINARY_PATH} 或 {METADATA_PATH}：{client_dir}"
        )

    selected = list(tables) if tables else list(FLATBUFFER_TABLES.keys())
    unknown = [t for t in selected if t not in FLATBUFFER_TABLES]
    if unknown:
        raise ValueError(f"不支持的表名：{unknown}（可选：{sorted(FLATBUFFER_TABLES)}）")

    print(f"[extract] 正在读取 IL2CPP 表结构：{client_dir}", flush=True)
    binary_pe_sha = pe_image_sha256_bytes(binary_path.read_bytes())
    metadata_sha = _sha256_file(metadata_path)
    schema = load_table_schema_from_client(
        client_dir,
        binary_pe_sha256=binary_pe_sha,
        metadata_sha256=metadata_sha,
        state=state,
        persist=True,
    )

    unity = configure_reader(PYTHON_TOOLS, CODEC_SOURCE)
    wanted = set(selected) | (RAW_ASSETS if include_bson else set())
    print(f"[extract] 正在扫描 anon/*.bin（目标 {len(wanted)} 项）...", flush=True)
    raw_map = _collect_anon_assets(client_dir, unity, wanted)

    written: list[dict[str, Any]] = []
    missing: list[str] = []

    for base in selected:
        out_name, root_type, is_dict = FLATBUFFER_TABLES[base]
        entry = raw_map.get(base)
        if entry is None:
            missing.append(base)
            continue
        asset_name, raw = entry
        reader = TableReader(memoryview(raw)[128:], schema)
        try:
            root = reader.indirect(0)
            if is_dict:
                value = reader.dictionary(
                    reader.field(root, 0), ["System.String", root_type], base
                )
            else:
                value = reader.object(root, root_type, base)
        finally:
            reader.close()

        dst = out_dir / out_name
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        dst.write_bytes(encoded)
        written.append({"name": out_name, "asset": asset_name, "bytes": len(encoded)})
        print(f"  [OK] {out_name:28s} <- {asset_name:28s} ({len(encoded) / 1024:.1f} KB)", flush=True)

    if include_bson:
        entry = raw_map.get("buff_template_data")
        if entry is None:
            missing.append("buff_template_data")
        else:
            asset_name, raw = entry
            dst = out_dir / "buff_template_data"
            dst.write_bytes(raw)
            written.append({"name": "buff_template_data", "asset": asset_name, "bytes": len(raw)})
            print(f"  [OK] {'buff_template_data':28s} <- {asset_name:28s} ({len(raw) / 1024:.1f} KB)", flush=True)

    elapsed = round(time.monotonic() - t0, 2)
    print(f"[extract] 完成：{len(written)} 项输出至 {out_dir}（耗时 {elapsed}s）", flush=True)
    if missing:
        print(f"[extract] 未在客户端找到：{missing}", file=sys.stderr)
    return {"out_dir": str(out_dir), "written": written, "missing": missing, "elapsed_sec": elapsed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="从正版《明日方舟》PC 2.8.01 客户端提取配置表 JSON 与 buff_template_data BSON。"
    )
    parser.add_argument(
        "--client",
        default="",
        help="官方客户端根目录（默认读取 ARKSTUDIO_CLIENT_DIR 或已登记客户端）",
    )
    parser.add_argument(
        "--out",
        default=str(state_root() / "client_data"),
        help="输出目录（默认 ark-battle/state/client_data）",
    )
    parser.add_argument(
        "--tables",
        default="",
        help=f"逗号分隔的表名子集（默认全量：{','.join(FLATBUFFER_TABLES)}）",
    )
    parser.add_argument("--no-bson", action="store_true", help="跳过导出 buff_template_data BSON")
    args = parser.parse_args(argv)

    client_dir = resolve_client_dir(args.client or None)
    if client_dir is None:
        print(
            "未找到官方客户端目录，请传入 --client <path> 或设置 ARKSTUDIO_CLIENT_DIR。",
            file=sys.stderr,
        )
        return 1

    tables = [t.strip() for t in args.tables.split(",") if t.strip()] if args.tables else None
    extract_client_data(
        client_dir,
        Path(args.out),
        tables=tables,
        include_bson=not args.no_bson,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
