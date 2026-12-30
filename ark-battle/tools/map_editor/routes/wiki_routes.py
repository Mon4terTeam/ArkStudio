"""Read-only Mechanics Wiki REST routes serving ``docs/mechanics/`` directly inside ArkStudio.

Exposes:
  - ``GET /api/wiki/tree``         : categorized document list & counts
  - ``GET /api/wiki/doc?path=...`` : Markdown document body + extracted TOC headings
  - ``GET /api/wiki/search?q=...`` : full-text search across all mechanics docs
  - ``GET /api/wiki/asset/...``    : static image/SVG assets referenced inside docs
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from http import HTTPStatus
import mimetypes
from pathlib import Path
import re
from typing import Any
from urllib.parse import unquote

from map_editor.routes import query_str


_CATEGORY_LABELS: dict[str, tuple[int, str]] = {
    "overview": (0, "总览与速查"),
    "engine": (1, "引擎基础"),
    "combat": (2, "数值与结算"),
    "unit": (3, "单位与技能"),
    "targeting": (4, "索敌与目标"),
    "status": (5, "状态与 Buff"),
    "map": (6, "地图与阻挡"),
    "stage": (7, "关卡与费用"),
    "special": (8, "特殊环境机制"),
    "modes": (9, "玩法模式"),
    "other": (10, "其他文档"),
}

_SKIP_DIRS = {".vitepress", "node_modules", ".git", "dist", "cache"}
_HIDDEN_INDEX_FILES: frozenset[str] = frozenset(
    {
        "FOR_AGENT.md",
        "CONTRIBUTING.md",
        "PROGRESS.md",
        "RUNTIME_BLOCKERS.md",
        "ARCHITECTURE.md",
    }
)
_OVERVIEW_ORDER = {
    "index.md": 0,
    "FOR_AGENT.md": 1,
    "ARCHITECTURE.md": 2,
    "GLOSSARY.md": 3,
    "ID_LOOKUP.md": 4,
    "LONGTAIL_CATALOG.md": 5,
    "PROGRESS.md": 6,
    "README.md": 7,
}


def _find_wiki_root() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[4] / "docs" / "mechanics",  # <repo>/docs/mechanics
        here.parents[3] / "docs" / "mechanics",  # portable <root>/docs/mechanics
        Path.cwd() / "docs" / "mechanics",
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand.resolve()
    return None


def _extract_title_and_excerpt(text: str, fallback: str) -> tuple[str, str]:
    title = fallback
    excerpt = ""
    in_frontmatter = False
    in_code = False
    for idx, raw_line in enumerate(text.splitlines()):
        line = raw_line.strip()
        if idx == 0 and line == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if line == "---":
                in_frontmatter = False
            continue
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line:
            continue
        if line.startswith("# ") and title == fallback:
            title = line[2:].strip()
            continue
        if not excerpt and not line.startswith(("#", "<", "|", "<!--", "---", ">")):
            plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
            plain = re.sub(r"[`*_~]", "", plain).strip()
            if len(plain) >= 6:
                excerpt = plain[:140]
                if title != fallback:
                    break
    return title, excerpt


def _extract_headings(text: str) -> list[dict[str, Any]]:
    headings: list[dict[str, Any]] = []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    if lines and lines[0].strip() == "---":
        i = 1
        while i < len(lines) and lines[i].strip() != "---":
            i += 1
        i += 1

    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("<!--"):
            while i < len(lines) and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        if line.startswith("```"):
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                i += 1
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.+?)\s*$", line)
        if m:
            level = len(m.group(1))
            label = re.sub(r"`([^`]+)`", r"\1", m.group(2)).strip()
            slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", label.lower()).strip("-") or f"h-{len(headings)}"
            headings.append({"level": level, "text": label, "id": f"{slug}-{len(headings)}"})
        i += 1
    return headings


def _build_wiki_index(root: Path) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for p in sorted(root.rglob("*.md")):
        if p.name in _HIDDEN_INDEX_FILES:
            continue
        rel = p.relative_to(root)
        parts = rel.parts
        if any(part.startswith(".") or part in _SKIP_DIRS for part in parts):
            continue
        # Skip deeply nested archived legacy docs unless specifically needed
        if len(parts) >= 2 and parts[0] == "assets":
            continue
        rel_posix = rel.as_posix()
        cat_key = "overview" if len(parts) == 1 else (parts[0] if parts[0] in _CATEGORY_LABELS else "other")
        try:
            head_text = p.read_text(encoding="utf-8", errors="ignore")[:4000]
        except OSError:
            continue
        title, excerpt = _extract_title_and_excerpt(head_text, p.stem)
        cat_order, cat_label = _CATEGORY_LABELS.get(cat_key, (99, cat_key))
        item_order = _OVERVIEW_ORDER.get(rel_posix, 50) if cat_key == "overview" else (0 if p.name.lower() == "readme.md" else 50)
        docs.append(
            {
                "path": rel_posix,
                "title": title,
                "excerpt": excerpt,
                "category": cat_key,
                "category_label": cat_label,
                "category_order": cat_order,
                "item_order": item_order,
                "size": p.stat().st_size,
            }
        )
    docs.sort(key=lambda d: (d["category_order"], d["item_order"], d["path"]))
    return docs


def handle_wiki_get(
    handler: Any,
    state: Any,
    path: str,
    qs: Mapping[str, Sequence[str]],
) -> bool:
    if not path.startswith("/api/wiki/"):
        return False

    root = _find_wiki_root()
    if root is None:
        handler._send_json(
            {"ok": False, "error": "未找到 docs/mechanics 文档目录"},
            HTTPStatus.NOT_FOUND,
        )
        return True

    if path == "/api/wiki/tree":
        docs = _build_wiki_index(root)
        cats: list[dict[str, Any]] = []
        seen: dict[str, dict[str, Any]] = {}
        for d in docs:
            ck = d["category"]
            if ck not in seen:
                grp = {"key": ck, "label": d["category_label"], "docs": []}
                seen[ck] = grp
                cats.append(grp)
            seen[ck]["docs"].append(
                {
                    "path": d["path"],
                    "title": d["title"],
                    "excerpt": d["excerpt"],
                    "size": d["size"],
                }
            )
        handler._send_json({"ok": True, "total": len(docs), "categories": cats})
        return True

    if path == "/api/wiki/doc":
        rel_raw = query_str(qs, "path").strip().split("#", 1)[0].lstrip("/")
        if not rel_raw:
            rel_raw = "index.md"
        if rel_raw.endswith(".html"):
            rel_raw = rel_raw[:-5] + ".md"
        target = (root / rel_raw).resolve()
        if not target.is_relative_to(root):
            handler._send_json({"ok": False, "error": "Forbidden path"}, HTTPStatus.FORBIDDEN)
            return True
        if target.is_dir():
            for cand_name in ("README.md", "index.md"):
                cand = target / cand_name
                if cand.is_file():
                    target = cand
                    rel_raw = target.relative_to(root).as_posix()
                    break
        elif not target.is_file() and not rel_raw.endswith(".md"):
            cand_md = (root / f"{rel_raw}.md").resolve()
            if cand_md.is_relative_to(root) and cand_md.is_file():
                target = cand_md
                rel_raw = target.relative_to(root).as_posix()
        if not target.is_file() or target.suffix.lower() != ".md":
            handler._send_json({"ok": False, "error": f"文档不存在: {rel_raw}"}, HTTPStatus.NOT_FOUND)
            return True
        content = target.read_text(encoding="utf-8", errors="replace")
        title, _ = _extract_title_and_excerpt(content, target.stem)
        rel_posix = target.relative_to(root).as_posix()
        parts = Path(rel_posix).parts
        cat_key = "overview" if len(parts) == 1 else (parts[0] if parts[0] in _CATEGORY_LABELS else "other")
        _, cat_label = _CATEGORY_LABELS.get(cat_key, (99, cat_key))
        handler._send_json(
            {
                "ok": True,
                "path": rel_posix,
                "title": title,
                "category": cat_key,
                "category_label": cat_label,
                "content": content,
                "headings": _extract_headings(content),
            }
        )
        return True

    if path == "/api/wiki/search":
        q = query_str(qs, "q").strip()
        if not q:
            handler._send_json({"ok": True, "query": "", "results": []})
            return True
        q_lower = q.lower()
        docs = _build_wiki_index(root)
        matches: list[dict[str, Any]] = []
        for d in docs:
            p = root / d["path"]
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            title_hit = q_lower in d["title"].lower() or q_lower in d["path"].lower()
            idx = text.lower().find(q_lower)
            if not title_hit and idx < 0:
                continue
            snippet = d["excerpt"]
            if idx >= 0:
                start = max(0, idx - 60)
                end = min(len(text), idx + len(q) + 120)
                snippet = re.sub(r"\s+", " ", text[start:end]).strip()
            matches.append(
                {
                    "path": d["path"],
                    "title": d["title"],
                    "category_label": d["category_label"],
                    "snippet": snippet,
                    "title_hit": title_hit,
                }
            )
            if len(matches) >= 50:
                break
        matches.sort(key=lambda m: (not m["title_hit"], m["path"]))
        handler._send_json({"ok": True, "query": q, "results": matches[:40]})
        return True

    if path.startswith("/api/wiki/asset/"):
        rel = unquote(path[len("/api/wiki/asset/"):]).lstrip("/")
        target = (root / rel).resolve()
        if not target.is_relative_to(root):
            handler._send_json({"ok": False, "error": "Forbidden asset path"}, HTTPStatus.FORBIDDEN)
            return True
        if not target.is_file():
            handler._send_json({"ok": False, "error": f"Asset not found: {rel}"}, HTTPStatus.NOT_FOUND)
            return True
        ctype, _ = mimetypes.guess_type(str(target))
        handler._send_bytes(target.read_bytes(), ctype or "application/octet-stream", cache_control="public, max-age=3600")
        return True

    return False
