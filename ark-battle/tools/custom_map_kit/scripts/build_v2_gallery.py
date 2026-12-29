#!/usr/bin/env python3
"""Build the unified 121-Theme Custom Map v2 Gallery (`index.html` + `results.json`).

Reads:
  - Canonical 121-theme order & baseline metadata from
    `ark-battle/exports/video_preview/custom_map_preview/gallery_manifest.json`
  - Existing captured summaries from `custom_map_v2/results.json` (backward compatibility
    for the original 10 benchmark maps + legacy `ur8` regression)
  - Per-theme live captures from `custom_map_v2/results_<tag>.json`
  - Tier 1+2 shadow A/B benchmark captures from `custom_map_v2/shadows_ab_results.json`
  - Declarative adapter metadata from `theme_adapters.theme_lighting_presets`

Outputs:
  - `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/results.json`
  - `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/index.html`

Features:
  - Full 121-theme aggregate KPIs (adapted/121, Tier 1&2 shadows/121, wins vs legacy,
    mean MAE Legacy -> v2+Shadows, C++ errors)
  - Live search, status/mood/category filters, and MAE/delta/lights sorting across both
    summary table rows and visual comparison cards
  - Non-sticky scrollable header, lightbox image zoom with caption, and link to `shadows_ab.html`
  - Strictly validates every rendered `<img>` path on disk so zero broken images are emitted
"""
from __future__ import annotations

import html
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from theme_adapters.theme_lighting_presets import (  # noqa: E402
    MOOD_PRESETS,
    THEME_LIGHTING_ADAPTERS,
    get_theme_adapter_meta,
    has_theme_adapter,
    reload_theme_adapters,
)

PREVIEW_ROOT = (ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview").resolve()
OUT_DIR = (PREVIEW_ROOT / "custom_map_v2").resolve()

MOOD_LABELS: dict[str, str] = {
    "daylight_crisp": "晴朗日照",
    "golden_sunset": "暖橘黄昏",
    "twilight_blue": "蓝调暮色",
    "lantern_courtyard": "夜庭灯火",
    "neon_night": "霓虹暗夜",
    "arctic_snow": "极地冰雪",
    "sci_fi_lab": "科幻室内",
    "crimson_ruin": "焦土废墟",
}


def _badge_class(delta: float | None) -> str:
    if delta is None:
        return "tie"
    if delta <= -1.0:
        return "good"
    if delta >= 1.5:
        return "warn"
    return "tie"


def _fmt_delta(delta: float | None) -> str:
    if delta is None:
        return "—"
    return f"{delta:+.2f}"


def _fmt_num(val: float | None) -> str:
    if val is None:
        return "—"
    return f"{val:.2f}"


def _stage_mode(st: dict[str, Any]) -> str:
    if st.get("standalone"):
        return "standalone"
    if st.get("native_hist"):
        return "native_hist"
    return "standard"


def _resolve_existing_img(rel_candidates: list[str | None]) -> str | None:
    """Return the first relative path (relative to OUT_DIR) whose target file exists on disk."""
    for rel in rel_candidates:
        if not rel:
            continue
        p = (OUT_DIR / rel).resolve()
        if p.is_file() and p.stat().st_size > 0:
            return rel
    return None


def _derive_categories(st: dict[str, Any], mode: str) -> list[str]:
    tags = st.get("tags") or []
    cats: list[str] = []
    if mode == "standard":
        cats.append("standard")
    else:
        cats.append("historical")
    if any("水体" in t for t in tags):
        cats.append("water")
    if any("冰雪" in t for t in tags):
        cats.append("snow")
    if any("夜战" in t or "灯光" in t for t in tags):
        cats.append("night")
    if any("植被" in t for t in tags):
        cats.append("foliage")
    if any("玻璃" in t for t in tags):
        cats.append("glass")
    if any("建筑" in t for t in tags):
        cats.append("urban")
    return cats


def _load_all_records() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load all 121 themes in gallery_manifest.json order, merging all captured results cleanly.

    Returns ``(all_121_entries, captured_only_entries)``.
    """
    reload_theme_adapters(reload_modules=False)

    gm_path = PREVIEW_ROOT / "gallery_manifest.json"
    if not gm_path.is_file():
        raise FileNotFoundError(f"gallery_manifest.json missing: {gm_path}")
    manifest_stages: list[dict[str, Any]] = (
        json.loads(gm_path.read_text(encoding="utf-8")).get("stages") or []
    )

    # 1. Existing results.json baseline (preserves original 10 benchmark maps + ur8 legacy)
    base_by_tag: dict[str, dict[str, Any]] = {}
    main_res = OUT_DIR / "results.json"
    if main_res.is_file():
        try:
            for m in json.loads(main_res.read_text(encoding="utf-8")).get("maps", []):
                if isinstance(m, dict) and m.get("tag"):
                    base_by_tag[m["tag"]] = m
        except Exception:
            pass

    # 2. Per-tag results_<tag>.json (from run_all_themes_v2.py or previous batch runs)
    per_tag_by_tag: dict[str, dict[str, Any]] = {}
    for rp in sorted(OUT_DIR.glob("results_*.json")):
        try:
            m = json.loads(rp.read_text(encoding="utf-8"))
            if isinstance(m, dict) and m.get("tag"):
                per_tag_by_tag[m["tag"]] = m
        except Exception:
            pass

    # 3. Tier 1+2 shadow A/B benchmark results
    shadow_ab_by_tag: dict[str, dict[str, Any]] = {}
    sh_path = OUT_DIR / "shadows_ab_results.json"
    if sh_path.is_file():
        try:
            for m in json.loads(sh_path.read_text(encoding="utf-8")).get("maps", []):
                if isinstance(m, dict) and m.get("tag"):
                    shadow_ab_by_tag[m["tag"]] = m
        except Exception:
            pass

    all_entries: list[dict[str, Any]] = []
    captured_entries: list[dict[str, Any]] = []

    for idx, st in enumerate(manifest_stages):
        tag = st["tag"]
        mode = _stage_mode(st)
        cats = _derive_categories(st, mode)
        metrics = st.get("metrics") or {}
        st_rt = st.get("runtime") or {}
        adapted_in_code = has_theme_adapter(tag)
        adapter_meta = get_theme_adapter_meta(tag) if adapted_in_code else None

        # Choose authoritative captured record if available
        per_tag = per_tag_by_tag.get(tag)
        base_rec = base_by_tag.get(tag)
        sh_ab = shadow_ab_by_tag.get(tag)

        # Fresh v2+shadows run from run_all_themes_v2.py always takes precedence
        if per_tag is not None and bool(per_tag.get("has_shadows_v2")):
            src = per_tag
            apply_sh_overlay = False
        elif per_tag is not None:
            src = per_tag
            apply_sh_overlay = sh_ab is not None
        elif base_rec is not None:
            src = base_rec
            apply_sh_overlay = sh_ab is not None
        else:
            src = None
            apply_sh_overlay = False

        if src is None:
            # Pending theme (not yet captured in custom_map_v2/)
            van_rel = _resolve_existing_img([f"images/{tag}_vanilla.png", f"../{tag}_1_vanilla.png"])
            leg_rel = _resolve_existing_img([f"images/{tag}_legacy.png", f"../{tag}_2_repro.png"])
            pending_rec: dict[str, Any] = {
                "order_index": idx,
                "tag": tag,
                "code": st["code"],
                "stage_id": st["stage_id"],
                "name": st["name"],
                "theme_label": st.get("theme_label", ""),
                "mode": mode,
                "tags": list(st.get("tags") or []),
                "categories": cats,
                "desc": (adapter_meta["title"] if adapter_meta else st["name"]),
                "captured": False,
                "adapted_in_code": adapted_in_code,
                "legacy_regression": False,
                "has_shadows_v2": False,
                "status": "pending_capture" if adapted_in_code else "pending",
                "config_path": None,
                "images": {
                    "vanilla": van_rel,
                    "legacy": leg_rel,
                    "rt_auto": None,
                    "preshadow": None,
                    "v2": None,
                    "v2_shadows": None,
                },
                "mae": {
                    "legacy": metrics.get("mae"),
                    "rt_auto": None,
                    "preshadow": None,
                    "v2": None,
                    "delta_vs_legacy": None,
                    "delta_vs_rt_auto": None,
                    "delta_vs_preshadow": None,
                },
                "rgb": {
                    "vanilla": metrics.get("vanilla_rgb"),
                    "legacy": metrics.get("repro_rgb"),
                    "rt_auto": None,
                    "preshadow": None,
                    "v2": None,
                },
                "runtime": {
                    "primary_shader": st_rt.get("primary_shader", ""),
                    "lighting_renderer": "pending",
                    "realtime_shader_loaded": False,
                    "heightfield_uploaded": False,
                    "local_lights_uploaded": 0,
                    "lighting_exposure": adapter_meta["exposure"] if adapter_meta else None,
                    "errors": [],
                },
                "lighting_summary": {
                    "mood": adapter_meta["mood"] if adapter_meta else "",
                    "source_module": adapter_meta["source_module"] if adapter_meta else "",
                },
            }
            all_entries.append(pending_rec)
            continue

        # Merge captured record cleanly
        rec = dict(src)
        rec["order_index"] = idx
        rec["tag"] = tag
        rec["code"] = st["code"]
        rec["stage_id"] = st["stage_id"]
        rec["name"] = st["name"]
        rec["theme_label"] = st.get("theme_label", "")
        rec["mode"] = mode
        rec["tags"] = list(st.get("tags") or [])
        rec["categories"] = cats
        rec["captured"] = True
        rec["adapted_in_code"] = adapted_in_code
        rec["mae"] = dict(rec.get("mae") or {})
        rec["rgb"] = dict(rec.get("rgb") or {})
        rec["images"] = dict(rec.get("images") or {})
        rec["runtime"] = dict(rec.get("runtime") or {})
        rec["lighting_summary"] = dict(rec.get("lighting_summary") or {})

        if apply_sh_overlay and sh_ab is not None and not rec.get("legacy_regression"):
            rec["has_shadows_v2"] = True
            rec["mae"]["preshadow"] = (
                sh_ab["mae_preshadow"]
                if sh_ab.get("mae_preshadow") is not None
                else rec["mae"].get("v2")
            )
            rec["mae"]["v2"] = sh_ab["mae_shadows"]
            rec["mae"]["delta_vs_legacy"] = sh_ab["delta_vs_legacy"]
            rec["mae"]["delta_vs_preshadow"] = sh_ab.get("delta_vs_preshadow")
            if rec["mae"].get("rt_auto") is not None:
                rec["mae"]["delta_vs_rt_auto"] = round(
                    sh_ab["mae_shadows"] - rec["mae"]["rt_auto"], 2
                )
            rec["rgb"]["preshadow"] = sh_ab.get("rgb_preshadow")
            rec["rgb"]["v2"] = sh_ab.get("rgb_shadows")
            rec["images"]["preshadow"] = f"images/{tag}_v2_preshadow.png"
            rec["images"]["v2_shadows"] = f"images/{tag}_v2_shadows.png"
            rec["config_path"] = f"configs/{tag}_v2_shadows.json"
            sh_rt = sh_ab.get("runtime") or {}
            rec["runtime"].update(
                {
                    "build_ms": sh_rt.get("build_ms", rec["runtime"].get("build_ms")),
                    "lighting_exposure": sh_rt.get(
                        "lighting_exposure", rec["runtime"].get("lighting_exposure")
                    ),
                    "local_lights_uploaded": sh_rt.get(
                        "local_lights_uploaded", rec["runtime"].get("local_lights_uploaded")
                    ),
                    "heightfield_uploaded": bool(sh_rt.get("heightfield_uploaded", False)),
                    "shadow_casters_upgraded": int(sh_rt.get("shadow_casters_upgraded", 0)),
                    "qs_shadows": sh_rt.get("qs_shadows", -1),
                    "qs_shadow_res": sh_rt.get("qs_shadow_res", -1),
                    "qs_shadow_casc": sh_rt.get("qs_shadow_casc", -1),
                    "qs_shadow_dist": sh_rt.get("qs_shadow_dist", -1.0),
                    "errors": sh_rt.get("errors", []),
                }
            )
        else:
            rec["has_shadows_v2"] = bool(rec.get("has_shadows_v2", False))
            if not rec["has_shadows_v2"]:
                rec["mae"].setdefault("preshadow", rec["mae"].get("v2"))
                rec["mae"].setdefault("delta_vs_preshadow", None)

        # Verify every image reference exists on disk (guarantees 0 broken images)
        rec["images"]["vanilla"] = _resolve_existing_img(
            [rec["images"].get("vanilla"), f"images/{tag}_vanilla.png", f"../{tag}_1_vanilla.png"]
        )
        rec["images"]["legacy"] = _resolve_existing_img(
            [rec["images"].get("legacy"), f"images/{tag}_legacy.png", f"../{tag}_2_repro.png"]
        )
        rec["images"]["rt_auto"] = _resolve_existing_img(
            [rec["images"].get("rt_auto"), f"images/{tag}_rt_auto.png"]
        )
        rec["images"]["preshadow"] = _resolve_existing_img(
            [rec["images"].get("preshadow"), f"images/{tag}_v2_preshadow.png"]
        )
        rec["images"]["v2_shadows"] = _resolve_existing_img(
            [rec["images"].get("v2_shadows"), f"images/{tag}_v2_shadows.png"]
        )
        rec["images"]["v2"] = _resolve_existing_img(
            [
                rec["images"].get("v2_shadows") if rec["has_shadows_v2"] else None,
                rec["images"].get("v2"),
                f"images/{tag}_v2_shadows.png" if rec["has_shadows_v2"] else f"images/{tag}_v2.png",
            ]
        )

        if rec.get("legacy_regression"):
            rec["status"] = "legacy_regression"
        elif rec["has_shadows_v2"]:
            rec["status"] = "v2_shadows"
        else:
            rec["status"] = "v2_pbr"

        if adapter_meta and not rec.get("legacy_regression"):
            rec["lighting_summary"]["mood"] = adapter_meta["mood"] or rec["lighting_summary"].get("mood", "")
            rec["lighting_summary"]["source_module"] = adapter_meta["source_module"]
            rec["lighting_summary"]["exposure"] = rec["runtime"].get(
                "lighting_exposure", adapter_meta["exposure"]
            )
            if not rec.get("desc"):
                rec["desc"] = adapter_meta["title"]

        # Only seed_core themes had a genuine pre-shadow realtime_pbr v2 capture
        # (prevents legacy scene_native regression captures like ur8 from being labeled preshadow PBR)
        if rec["lighting_summary"].get("source_module") != "seed_core":
            rec["images"]["preshadow"] = None
            rec["mae"]["preshadow"] = None
            rec["mae"]["delta_vs_preshadow"] = None
            rec["rgb"]["preshadow"] = None

        all_entries.append(rec)
        captured_entries.append(rec)

    return all_entries, captured_entries


def _build_summary(
    all_entries: list[dict[str, Any]],
    captured_entries: list[dict[str, Any]],
) -> dict[str, Any]:
    total_catalog = len(all_entries)
    v2_maps = [m for m in captured_entries if not m.get("legacy_regression")]
    sh_maps = [m for m in v2_maps if m.get("has_shadows_v2")]
    pbr_only_maps = [m for m in v2_maps if not m.get("has_shadows_v2")]
    legacy_reg_maps = [m for m in captured_entries if m.get("legacy_regression")]
    pending_entries = [m for m in all_entries if not m.get("captured")]

    nv2 = len(v2_maps)
    mean_leg = round(sum(m["mae"]["legacy"] for m in v2_maps) / max(1, nv2), 2) if nv2 else 0.0
    mean_v2 = round(sum(m["mae"]["v2"] for m in v2_maps) / max(1, nv2), 2) if nv2 else 0.0
    wins_leg = sum(1 for m in v2_maps if m["mae"]["v2"] < m["mae"]["legacy"])
    regressions_leg = sum(1 for m in v2_maps if m["mae"]["delta_vs_legacy"] >= 1.5)

    nsh = len(sh_maps)
    sh_leg = round(sum(m["mae"]["legacy"] for m in sh_maps) / max(1, nsh), 2) if nsh else 0.0
    sh_v2 = round(sum(m["mae"]["v2"] for m in sh_maps) / max(1, nsh), 2) if nsh else 0.0
    sh_wins = sum(1 for m in sh_maps if m["mae"]["v2"] < m["mae"]["legacy"])
    sh_pre_vals = [m["mae"]["preshadow"] for m in sh_maps if m["mae"].get("preshadow") is not None]
    sh_pre = round(sum(sh_pre_vals) / len(sh_pre_vals), 2) if sh_pre_vals else None

    core_ab = [
        m
        for m in sh_maps
        if (m.get("lighting_summary") or {}).get("source_module") == "seed_core"
        and m["mae"].get("preshadow") is not None
    ]
    ncab = len(core_ab)
    cab_leg = round(sum(m["mae"]["legacy"] for m in core_ab) / max(1, ncab), 2) if ncab else 0.0
    cab_pre = round(sum(m["mae"]["preshadow"] for m in core_ab) / max(1, ncab), 2) if ncab else 0.0
    cab_v2 = round(sum(m["mae"]["v2"] for m in core_ab) / max(1, ncab), 2) if ncab else 0.0
    cab_wins = sum(1 for m in core_ab if m["mae"]["v2"] < m["mae"]["legacy"])

    total_errors = sum(len(m["runtime"].get("errors") or []) for m in captured_entries)
    pbr_loaded = sum(1 for m in v2_maps if m["runtime"].get("realtime_shader_loaded"))
    hf_uploaded = sum(1 for m in sh_maps if m["runtime"].get("heightfield_uploaded"))
    qs_ok = sum(1 for m in sh_maps if int(m["runtime"].get("qs_shadows", -1)) == 2)
    ur8 = next((m for m in captured_entries if m["tag"] == "ur8"), None)

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "metric": "exact_full_frame_mae_rgb",
        "aggregate": {
            "total_catalog_themes": total_catalog,
            "adapted_in_code_count": len(THEME_LIGHTING_ADAPTERS),
            "captured_total_count": len(captured_entries),
            "v2_maps_count": nv2,
            "shadow_maps_count": nsh,
            "pbr_only_count": len(pbr_only_maps),
            "legacy_regression_count": len(legacy_reg_maps),
            "pending_count": len(pending_entries),
            "mean_legacy_mae": mean_leg,
            "mean_v2_mae": mean_v2,
            "mean_delta_vs_legacy": round(mean_v2 - mean_leg, 2) if nv2 else 0.0,
            "wins_vs_legacy": wins_leg,
            "win_rate_pct": round(100.0 * wins_leg / nv2, 1) if nv2 else 0.0,
            "regressions_vs_legacy": regressions_leg,
            "shadow_legacy_mae": sh_leg,
            "shadow_preshadow_mae": sh_pre,
            "shadow_v2_mae": sh_v2,
            "shadow_delta_vs_legacy": round(sh_v2 - sh_leg, 2) if nsh else 0.0,
            "shadow_wins_vs_legacy": sh_wins,
            "core_ab_count": ncab,
            "core_ab_legacy_mae": cab_leg,
            "core_ab_preshadow_mae": cab_pre,
            "core_ab_v2_mae": cab_v2,
            "core_ab_delta_vs_legacy": round(cab_v2 - cab_leg, 2) if ncab else 0.0,
            "core_ab_delta_vs_preshadow": round(cab_v2 - cab_pre, 2) if ncab else 0.0,
            "core_ab_wins_vs_legacy": cab_wins,
            "v2_shader_loaded": pbr_loaded,
            "heightfield_uploaded_count": hf_uploaded,
            "qs_shadows_ok_count": qs_ok,
            "total_errors": total_errors,
            "ur8_renderer": (ur8["runtime"].get("lighting_renderer", "unknown") if ur8 else "not_run"),
        },
        "pending_tags": [m["tag"] for m in pending_entries],
        # Keep `maps` strictly as captured maps so re-running build_v2_gallery.py is 100% idempotent
        "maps": captured_entries,
    }


def _render_html(
    all_entries: list[dict[str, Any]],
    summary: dict[str, Any],
) -> str:
    agg = summary["aggregate"]
    total_cat = agg["total_catalog_themes"]
    has_shadows_ab_page = (OUT_DIR / "shadows_ab.html").is_file()
    has_original_maps_page = (OUT_DIR / "original_maps.html").is_file()
    has_mechanics_demo_page = (OUT_DIR / "mechanics_demo.html").is_file()

    # Count moods present in dataset
    mood_counts: dict[str, int] = {k: 0 for k in MOOD_PRESETS}
    for m in all_entries:
        md = str((m.get("lighting_summary") or {}).get("mood") or "")
        if md:
            mood_counts[md] = mood_counts.get(md, 0) + 1

    cat_counts: dict[str, int] = {}
    for m in all_entries:
        for c in m.get("categories") or []:
            cat_counts[c] = cat_counts.get(c, 0) + 1

    table_rows: list[str] = []
    cards_html: list[str] = []

    for m in all_entries:
        tag = html.escape(m["tag"])
        is_cap = bool(m.get("captured"))
        is_leg = bool(m.get("legacy_regression"))
        has_sh = bool(m.get("has_shadows_v2"))
        status = m["status"]
        mode = m["mode"]
        mae = m["mae"]
        rgb = m["rgb"]
        rt = m["runtime"]
        ls = m.get("lighting_summary") or {}
        mood = str(ls.get("mood") or "")
        cats_str = ",".join(m.get("categories") or [])

        d_leg = mae.get("delta_vs_legacy")
        d_pre = mae.get("delta_vs_preshadow")
        v2_mae = mae.get("v2")
        leg_mae = mae.get("legacy")
        is_win = (is_cap and not is_leg and v2_mae is not None and leg_mae is not None and v2_mae < leg_mae)
        is_reg = (is_cap and not is_leg and d_leg is not None and d_leg >= 1.5)

        if not is_cap:
            if m.get("adapted_in_code"):
                mode_pill = '<span class="pill pending">已写预设·待捕获</span>'
            else:
                mode_pill = '<span class="pill pending">待适配</span>'
        elif is_leg:
            mode_pill = '<span class="pill neutral">scene_native</span>'
        elif has_sh:
            mode_pill = '<span class="pill sh">PBR + Tier1&amp;2 阴影</span>'
        else:
            mode_pill = '<span class="pill pbr">realtime_pbr</span>'

        mode_tag = (
            '<span class="mini-tag hist">历史原生</span>'
            if mode == "native_hist"
            else ('<span class="mini-tag hist">历史直载</span>' if mode == "standalone" else "")
        )

        lights_num = int(rt.get("local_lights_uploaded") or 0) if (is_cap and not is_leg) else -1
        lights_cell = str(lights_num) if lights_num >= 0 else "—"
        exp_raw = rt.get("lighting_exposure")
        exp_cell = f"{float(exp_raw):.2f}" if (is_cap and exp_raw is not None) else "—"
        errs = len(rt.get("errors") or [])

        # Sortable numeric attributes (sentinel values keep pending rows at bottom)
        sort_order = int(m["order_index"])
        sort_v2 = f"{v2_mae:.4f}" if v2_mae is not None else "9999"
        sort_leg = f"{leg_mae:.4f}" if leg_mae is not None else "9999"
        sort_dleg = f"{d_leg:.4f}" if d_leg is not None else "9999"

        search_hay = html.escape(
            " ".join(
                [
                    m["tag"],
                    m["code"],
                    m["name"],
                    m["stage_id"],
                    m.get("theme_label", ""),
                    m.get("desc", ""),
                    mood,
                    MOOD_LABELS.get(mood, ""),
                    mode,
                    str(rt.get("primary_shader", "")),
                    " ".join(m.get("tags") or []),
                ]
            ).lower()
        )

        common_attrs = (
            f'data-tag="{tag}" data-status="{status}" data-captured="{"1" if is_cap else "0"}" '
            f'data-shadow="{"1" if has_sh else "0"}" data-win="{"1" if is_win else "0"}" '
            f'data-reg="{"1" if is_reg else "0"}" data-mood="{html.escape(mood)}" '
            f'data-cats="{html.escape(cats_str)}" data-mode="{html.escape(mode)}" '
            f'data-order="{sort_order}" data-v2mae="{sort_v2}" data-legmae="{sort_leg}" '
            f'data-dleg="{sort_dleg}" data-lights="{lights_num}" data-search="{search_hay}"'
        )

        dleg_cell = (
            f'<span class="pill {_badge_class(d_leg)}">{_fmt_delta(d_leg)}</span>'
            if d_leg is not None
            else "—"
        )
        dpre_cell = (
            f'<span class="pill {_badge_class(d_pre)}">{_fmt_delta(d_pre)}</span>'
            if (has_sh and d_pre is not None)
            else "—"
        )
        mood_label = MOOD_LABELS.get(mood, mood) if mood else "—"

        table_rows.append(
            f"""<tr {common_attrs}>
          <td class="num muted">{sort_order + 1}</td>
          <td><a href="#card-{tag}"><b>{html.escape(m['code'])}</b></a></td>
          <td>{html.escape(m['name'])} {mode_tag}</td>
          <td>{mode_pill}</td>
          <td class="muted">{html.escape(mood_label)}</td>
          <td class="num">{_fmt_num(leg_mae)}</td>
          <td class="num"><b>{_fmt_num(v2_mae)}</b></td>
          <td class="num">{dleg_cell}</td>
          <td class="num">{dpre_cell}</td>
          <td class="num">{exp_cell}</td>
          <td class="num">{lights_cell}</td>
          <td class="num">{errs if is_cap else '—'}</td>
        </tr>"""
        )

        # Build visual card
        imgs = m["images"]
        if not is_cap:
            # Lightweight pending card (only verified existing vanilla/legacy images -> 0 broken images)
            pending_figs: list[str] = []
            if imgs.get("vanilla"):
                pending_figs.append(
                    f'<figure><figcaption>1. 官方原版 Vanilla · RGB {rgb.get("vanilla")}</figcaption>'
                    f'<img src="{html.escape(imgs["vanilla"])}" loading="lazy" decoding="async" alt="{tag} vanilla"></figure>'
                )
            if imgs.get("legacy"):
                pending_figs.append(
                    f'<figure><figcaption>2. 旧版 scene_native · MAE <b>{_fmt_num(leg_mae)}</b></figcaption>'
                    f'<img src="{html.escape(imgs["legacy"])}" loading="lazy" decoding="async" alt="{tag} legacy"></figure>'
                )
            pending_figs.append(
                '<figure class="pending-slot"><figcaption>3. 重构 v2 + Tier 1&amp;2 实时阴影</figcaption>'
                '<div class="placeholder">待适配并实机捕获<br><code>run_all_themes_v2.py --tags '
                f'{tag}</code></div></figure>'
            )
            cards_html.append(
                f"""<section class="card pending-card" id="card-{tag}" {common_attrs}>
  <div class="card-head">
    <div>
      <h2>#{sort_order + 1} {html.escape(m['code'])} · {html.escape(m['name'])} {mode_tag}</h2>
    </div>
    <div class="badges">
      <span class="badge pending">{'已写预设 · 待实机捕获' if m.get('adapted_in_code') else '待适配'}</span>
      <span class="badge neutral">Legacy MAE: {_fmt_num(leg_mae)}</span>
    </div>
  </div>
  <p class="meta">
    <code>{html.escape(m['stage_id'])}</code> ｜ Theme: <code>{html.escape(m.get('theme_label', ''))}</code> ｜
    Shader: <code>{html.escape(str(rt.get('primary_shader', '')))}</code> ｜
    Tags: <b>{html.escape(', '.join(m.get('tags') or []))}</b>
  </p>
  <div class="grid3">
    {''.join(pending_figs)}
  </div>
</section>"""
            )
            continue

        cfg_href = html.escape(m.get("config_path") or "")
        cfg_link = f' ｜ <a href="{cfg_href}">v2 JSON</a>' if cfg_href else ""

        if is_leg:
            leg_figs: list[str] = []
            if imgs.get("vanilla"):
                leg_figs.append(
                    f'<figure><figcaption>1. Vanilla {html.escape(m["code"])}</figcaption>'
                    f'<img src="{html.escape(imgs["vanilla"])}" loading="lazy" decoding="async" alt="{tag} vanilla"></figure>'
                )
            if imgs.get("legacy"):
                leg_figs.append(
                    f'<figure><figcaption>2. Legacy Baseline (MAE {_fmt_num(leg_mae)})</figcaption>'
                    f'<img src="{html.escape(imgs["legacy"])}" loading="lazy" decoding="async" alt="{tag} legacy"></figure>'
                )
            if imgs.get("v2"):
                leg_figs.append(
                    f'<figure class="hi"><figcaption>3. Live Regression scene_native (MAE {_fmt_num(v2_mae)})</figcaption>'
                    f'<img src="{html.escape(imgs["v2"])}" loading="lazy" decoding="async" alt="{tag} live"></figure>'
                )
            cards_html.append(
                f"""<section class="card legacy-card" id="card-{tag}" {common_attrs}>
  <div class="card-head">
    <div>
      <h2>#{sort_order + 1} {html.escape(m['code'])} · {html.escape(m['name'])} {mode_tag} <span class="desc">— Legacy scene_native 兼容回归</span></h2>
    </div>
    <div class="badges">
      <span class="badge neutral">Renderer: {html.escape(str(rt.get('lighting_renderer', 'scene_native')))}</span>
      <span class="badge good">MAE {_fmt_num(v2_mae)} (baseline {_fmt_num(leg_mae)}, {_fmt_delta(d_leg)})</span>
      <span class="badge good">Errors: {errs}</span>
    </div>
  </div>
  <p class="meta">
    <code>{html.escape(m['stage_id'])}</code> ｜ 原样加载旧版 <code>map_config.json</code>（向后兼容验证）｜
    Build: <b>{rt.get('build_ms', 0)}ms</b> ｜ RGB (Van → Live): <b>{rgb.get('vanilla')}</b> → <b>{rgb.get('v2')}</b>
  </p>
  <div class="grid3">
    {''.join(leg_figs)}
  </div>
</section>"""
            )
            continue

        # Standard / Historical v2 PBR or v2 + Tier 1&2 Shadows card
        cnt = ls.get("counts") or {}
        cnt_str = (
            f" ({cnt.get('area', 0)}A/{cnt.get('point', 0)}P/{cnt.get('spot', 0)}S)"
            if cnt
            else ""
        )
        sh_meta = ""
        if has_sh:
            sh_meta = (
                f" ｜ <b>Tier 1&amp;2 阴影</b>: qs={rt.get('qs_shadows', 2)} "
                f"({rt.get('qs_shadow_casc', 4)}c/{rt.get('qs_shadow_dist', 65.0)}u) + "
                f"高度场 AO (<b>{'ON' if rt.get('heightfield_uploaded') else 'OFF'}</b>)"
            )

        badges = [
            f'<span class="badge {_badge_class(d_leg)}">vs Legacy: {_fmt_num(leg_mae)} → {_fmt_num(v2_mae)} ({_fmt_delta(d_leg)})</span>'
        ]
        if has_sh and d_pre is not None:
            badges.append(
                f'<span class="badge {_badge_class(d_pre)}">阴影净收益: {_fmt_delta(d_pre)}</span>'
            )
        elif mae.get("rt_auto") is not None:
            d_rt = mae.get("delta_vs_rt_auto")
            badges.append(
                f'<span class="badge {_badge_class(d_rt)}">vs rt_auto: {_fmt_num(mae["rt_auto"])} → {_fmt_num(v2_mae)} ({_fmt_delta(d_rt)})</span>'
            )
        badges.append(
            f'<span class="badge {"good" if errs == 0 else "warn"}">Errors: {errs}</span>'
        )

        # Pick panel layout based on verified available images (never emit broken <img>)
        figs: list[str] = []
        if imgs.get("vanilla"):
            figs.append(
                f'<figure><figcaption>1. 官方原版 Vanilla · RGB {rgb.get("vanilla")}</figcaption>'
                f'<img src="{html.escape(imgs["vanilla"])}" loading="lazy" decoding="async" alt="{tag} vanilla"></figure>'
            )
        if imgs.get("legacy"):
            figs.append(
                f'<figure><figcaption>2. 旧版 scene_native · MAE <b>{_fmt_num(leg_mae)}</b></figcaption>'
                f'<img src="{html.escape(imgs["legacy"])}" loading="lazy" decoding="async" alt="{tag} legacy"></figure>'
            )
        if has_sh and imgs.get("preshadow") and mae.get("preshadow") is not None:
            figs.append(
                f'<figure><figcaption>3. 重构 v2（无新阴影）· MAE <b>{_fmt_num(mae["preshadow"])}</b></figcaption>'
                f'<img src="{html.escape(imgs["preshadow"])}" loading="lazy" decoding="async" alt="{tag} preshadow"></figure>'
            )
        elif (not has_sh) and imgs.get("rt_auto") and mae.get("rt_auto") is not None:
            figs.append(
                f'<figure><figcaption>3. 旧原型 rt_auto · MAE <b>{_fmt_num(mae["rt_auto"])}</b></figcaption>'
                f'<img src="{html.escape(imgs["rt_auto"])}" loading="lazy" decoding="async" alt="{tag} rt_auto"></figure>'
            )

        final_img = imgs.get("v2_shadows") if has_sh else imgs.get("v2")
        final_idx = len(figs) + 1
        final_label = (
            f"{final_idx}. 重构 v2 + Tier 1&amp;2 实时阴影 · MAE <b>{_fmt_num(v2_mae)}</b> ({_fmt_delta(d_leg)})"
            if has_sh
            else f"{final_idx}. 重构 4 层 v2 · MAE <b>{_fmt_num(v2_mae)}</b> ({_fmt_delta(d_leg)})"
        )
        if final_img:
            figs.append(
                f'<figure class="hi"><figcaption>{final_label}</figcaption>'
                f'<img src="{html.escape(final_img)}" loading="lazy" decoding="async" alt="{tag} v2"></figure>'
            )

        grid_cls = "grid4" if len(figs) >= 4 else "grid3"
        desc_str = m.get("desc") or ""
        desc_html = (
            f' <span class="desc">— {html.escape(desc_str)}</span>'
            if desc_str and desc_str != m["name"]
            else ""
        )

        cards_html.append(
            f"""<section class="card {'shadow-card' if has_sh else ''}" id="card-{tag}" {common_attrs}>
  <div class="card-head">
    <div>
      <h2>#{sort_order + 1} {html.escape(m['code'])} · {html.escape(m['name'])} {mode_tag}{desc_html}</h2>
    </div>
    <div class="badges">{''.join(badges)}</div>
  </div>
  <p class="meta">
    <code>{html.escape(m['stage_id'])}</code> ｜ Mood: <b>{html.escape(mood_label)}</b> ({html.escape(mood or 'custom')}) ｜
    Exposure: <b>{exp_cell}</b> ｜
    Local Lights: <b>{lights_cell}</b>{cnt_str}{sh_meta} ｜
    Build: <b>{rt.get('build_ms', 0)}ms</b> ｜
    RGB (Van → v2): <b>{rgb.get('vanilla')}</b> → <b>{rgb.get('v2')}</b>{cfg_link}
  </p>
  <div class="{grid_cls}">
    {''.join(figs)}
  </div>
</section>"""
        )

    mood_btns = ['<button class="fbtn active" data-mood="all">全部氛围</button>']
    for mk in MOOD_PRESETS:
        cnt = mood_counts.get(mk, 0)
        lbl = MOOD_LABELS.get(mk, mk)
        mood_btns.append(
            f'<button class="fbtn" data-mood="{html.escape(mk)}">{html.escape(lbl)} ({cnt})</button>'
        )

    cat_defs = [
        ("all", "全部类别", total_cat),
        ("standard", "标准关卡", cat_counts.get("standard", 0)),
        ("historical", "历史热更", cat_counts.get("historical", 0)),
        ("water", "水体/折射", cat_counts.get("water", 0)),
        ("snow", "冰雪", cat_counts.get("snow", 0)),
        ("night", "夜战/灯光", cat_counts.get("night", 0)),
        ("foliage", "植被", cat_counts.get("foliage", 0)),
        ("glass", "透明玻璃", cat_counts.get("glass", 0)),
    ]
    cat_btns = [
        f'<button class="fbtn {"active" if k == "all" else ""}" data-cat="{k}">{lbl} ({c})</button>'
        for k, lbl, c in cat_defs
    ]

    # Default status filter: show captured maps first when partially complete, all when 121/121 done
    default_status = "all" if agg["pending_count"] == 0 else "captured"

    orig_maps_link = (
        '<a class="cta-btn" href="original_maps.html">查看 8 张原创跨主题地图 + 3 水体热切 + 12 生态零宿主展示 →</a>'
        if has_original_maps_page
        else ""
    )
    mech_demo_link = (
        '<a class="cta-btn" href="mechanics_demo.html">查看全游功能机制 &amp; 导演系统/实时地块变换 43+1 实机基准展厅 (90 图) →</a>'
        if has_mechanics_demo_page
        else ""
    )
    editor_link = '<a class="cta-btn" href="/editor/">🛠 交互式地图编辑器 (/editor/) →</a>'
    sh_ab_link = (
        f'<a class="cta-btn {"sec" if (has_original_maps_page or has_mechanics_demo_page) else ""}" href="shadows_ab.html">查看 Core-{agg["core_ab_count"]} Tier 1+2 实时阴影专项 A/B 对比页 →</a>'
        if has_shadows_ab_page
        else ""
    )

    if agg.get("core_ab_count", 0) > 0:
        kpi3_label = f"Core-{agg['core_ab_count']} 实时阴影 A/B（旧版 → 无阴影 → Tier 1&amp;2）"
        kpi3_val = f"{agg['core_ab_legacy_mae']:.2f} → {agg['core_ab_preshadow_mae']:.2f} → {agg['core_ab_v2_mae']:.2f}"
        kpi3_sub = (
            f"Δ vs Legacy: {_fmt_delta(agg['core_ab_delta_vs_legacy'])} ｜ "
            f"阴影净收益: {_fmt_delta(agg['core_ab_delta_vs_preshadow'])} ({agg['core_ab_wins_vs_legacy']}/{agg['core_ab_count']} 胜出)"
        )
    else:
        kpi3_label = f"Tier 1&amp;2 实时阴影 {agg['shadow_maps_count']} 图均值 MAE"
        kpi3_val = f"{agg['shadow_legacy_mae']:.2f} → {agg['shadow_v2_mae']:.2f}"
        kpi3_sub = (
            f"Δ vs Legacy: {_fmt_delta(agg['shadow_delta_vs_legacy'])} ({agg['shadow_wins_vs_legacy']}/{agg['shadow_maps_count']} 胜出)"
            if agg["shadow_maps_count"] > 0
            else "尚未捕获 Tier 1+2 阴影图"
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>明日方舟自定义地图 v2 · 全 {total_cat} 主题实机总览 + Tier 1&amp;2 实时阴影</title>
<style>
  :root {{
    --bg: #0d1117; --surface: #161b22; --surface-2: #1c222b; --border: #30363d;
    --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff; --green: #3fb950;
    --amber: #d29922; --red: #f85149; --purple: #a371f7;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 20px 24px 48px; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    line-height: 1.5;
  }}
  a {{ color: var(--accent); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  /* Non-sticky scrollable header */
  header {{
    position: static;
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 12px; padding: 18px 22px; margin-bottom: 18px;
  }}
  header h1 {{ margin: 0 0 6px; font-size: 22px; }}
  header p {{ margin: 4px 0; color: var(--muted); font-size: 14px; }}
  .cta-bar {{ margin-top: 12px; display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }}
  .cta-btn {{
    display: inline-block; padding: 7px 14px; border-radius: 8px; font-weight: 700; font-size: 13.5px;
    background: #1f6feb; color: #fff; border: 1px solid #388bfd;
  }}
  .cta-btn:hover {{ background: #388bfd; text-decoration: none; }}
  .cta-btn.sec {{ background: var(--surface-2); color: var(--text); border-color: var(--border); }}
  .cta-btn.sec:hover {{ border-color: var(--accent); }}
  .kpi-row {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(225px, 1fr));
    gap: 12px; margin-top: 14px;
  }}
  .kpi {{ background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; }}
  .kpi .label {{ font-size: 12px; color: var(--muted); }}
  .kpi .val {{ font-size: 20px; font-weight: 700; margin-top: 2px; }}
  .kpi .sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
  .controls {{
    display: flex; flex-direction: column; gap: 10px; margin-bottom: 16px;
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px;
  }}
  .ctrl-row {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
  .ctrl-label {{ font-size: 12px; color: var(--muted); font-weight: 600; min-width: 44px; }}
  .controls input, .controls select {{
    background: #0d1117; color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 6px 10px; font-size: 13.5px;
  }}
  .controls input {{ flex: 1; min-width: 220px; }}
  .fbtn {{
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 999px; padding: 4px 11px; font-size: 12px; cursor: pointer; font-weight: 600;
  }}
  .fbtn:hover {{ border-color: var(--accent); }}
  .fbtn.active {{ background: #1f6feb33; color: #79c0ff; border-color: #388bfd; }}
  .result-count {{ margin-left: auto; font-size: 12.5px; color: var(--muted); font-weight: 600; }}
  .table-wrap {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 12px; padding: 12px 16px; margin-bottom: 22px; overflow-x: auto;
    max-height: 520px; overflow-y: auto;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 6px 9px; border-bottom: 1px solid #262c36; text-align: left; white-space: nowrap; }}
  th {{ color: var(--muted); font-weight: 600; background: var(--surface); }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  td.muted {{ color: var(--muted); }}
  tr:last-child td {{ border-bottom: none; }}
  .pill, .badge {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
  .pill.good, .badge.good {{ background: #163822; color: var(--green); border: 1px solid #2ea043; }}
  .pill.tie, .badge.tie {{ background: #2b2615; color: var(--amber); border: 1px solid #9e6a03; }}
  .pill.warn, .badge.warn {{ background: #3b1b1e; color: var(--red); border: 1px solid #da3633; }}
  .pill.pbr {{ background: #192b47; color: var(--accent); border: 1px solid #1f6feb; }}
  .pill.sh {{ background: #13392e; color: #56d364; border: 1px solid #2ea043; }}
  .pill.neutral, .badge.neutral {{ background: #25203a; color: var(--purple); border: 1px solid #6e40c9; }}
  .pill.pending, .badge.pending {{ background: #21262d; color: var(--muted); border: 1px solid #30363d; }}
  .mini-tag {{
    display: inline-block; font-size: 11px; padding: 1px 6px; border-radius: 4px;
    margin-left: 4px; vertical-align: middle; font-weight: 600;
  }}
  .mini-tag.hist {{ background: #2d2044; color: #c297ff; border: 1px solid #6e40c9; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px; margin-bottom: 20px; }}
  .shadow-card {{ border-color: #2ea04388; }}
  .legacy-card {{ border-color: #6e40c9; }}
  .pending-card {{ border-style: dashed; border-color: #30363d; opacity: 0.92; }}
  .card-head {{
    display: flex; justify-content: space-between; align-items: flex-start;
    gap: 12px; flex-wrap: wrap; margin-bottom: 6px;
  }}
  .card h2 {{ margin: 0; font-size: 16.5px; }}
  .desc {{ font-weight: 400; color: var(--muted); font-size: 13px; }}
  .badges {{ display: flex; gap: 6px; flex-wrap: wrap; }}
  .meta {{ margin: 0 0 12px; font-size: 12.5px; color: #9da7b3; line-height: 1.6; }}
  .meta b {{ color: #e6edf3; }}
  .meta code {{ background: #0d1117; padding: 1px 5px; border-radius: 4px; color: #79c0ff; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }}
  .grid3 {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }}
  @media (max-width: 1200px) {{ .grid4, .grid3 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
  @media (max-width: 720px) {{ .grid4, .grid3 {{ grid-template-columns: repeat(1, minmax(0, 1fr)); }} }}
  figure {{ margin: 0; background: #0d1117; border: 1px solid #262c36; border-radius: 8px; overflow: hidden; }}
  figure.hi {{ border-color: #388bfd; }}
  figure.pending-slot {{ display: flex; flex-direction: column; }}
  .placeholder {{
    flex: 1; min-height: 140px; display: flex; flex-direction: column; align-items: center;
    justify-content: center; gap: 6px; color: var(--muted); font-size: 13px; text-align: center; padding: 16px;
  }}
  figcaption {{ padding: 6px 9px; font-size: 12px; color: #c9d1d9; border-bottom: 1px solid #262c36; }}
  figure.hi figcaption {{ color: #79c0ff; font-weight: 600; }}
  img {{ width: 100%; display: block; cursor: zoom-in; }}
  .hidden {{ display: none !important; }}
  .lightbox {{
    display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.90);
    z-index: 9999; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 20px;
  }}
  .lightbox.open {{ display: flex; }}
  .lightbox img {{ max-width: 95vw; max-height: 88vh; width: auto; border-radius: 8px; border: 1px solid var(--border); cursor: zoom-out; }}
  .lightbox-cap {{ color: #e6edf3; font-size: 14px; font-weight: 600; }}
</style>
</head>
<body>
<header>
  <h1>明日方舟自定义地图 v2 · 全 {total_cat} 主题四层架构实机总览（已实机 {agg['v2_maps_count']}/{total_cat}）</h1>
  <p>
    更新于 {html.escape(summary['generated_at'])} · 自定义地图引擎优先（四层架构零启发式），全部主题包通过
    <code>CustomMapBuilder.from_theme_pack</code> + 模块化 <code>presets/*.py</code> 声明式组装；
    支持 <b>Tier 1（4 级联 VeryHigh 软阴影 + 9-tap PCF + 阴影冷调压暗）+ Tier 2（128×128 GPU 高度场接触/宏观 AO + 局部灯挡墙 Raymarch）</b>。
  </p>
  <div class="cta-bar">
    {editor_link}
    {orig_maps_link}
    {mech_demo_link}
    {sh_ab_link}
  </div>
  <div class="kpi-row">
    <div class="kpi">
      <div class="label">全主题适配进度（PBR / Tier 1&amp;2 阴影）</div>
      <div class="val">{agg['v2_maps_count']} / {total_cat} 已实机 · {agg['shadow_maps_count']} 阴影</div>
      <div class="sub">代码预设已注册: {agg['adapted_in_code_count']}/{total_cat} ｜ 待捕获: {agg['pending_count']}</div>
    </div>
    <div class="kpi">
      <div class="label">已实机 {agg['v2_maps_count']} 图均值 MAE（Legacy → v2）</div>
      <div class="val">{agg['mean_legacy_mae']:.2f} → {agg['mean_v2_mae']:.2f}</div>
      <div class="sub">Δ vs Legacy: {_fmt_delta(agg['mean_delta_vs_legacy'])}（{agg['wins_vs_legacy']}/{agg['v2_maps_count']} 胜出 · {agg['win_rate_pct']:.1f}%）</div>
    </div>
    <div class="kpi">
      <div class="label">{kpi3_label}</div>
      <div class="val">{kpi3_val}</div>
      <div class="sub">{kpi3_sub}</div>
    </div>
    <div class="kpi">
      <div class="label">C++ 引擎稳定性与校验</div>
      <div class="val">{agg['v2_shader_loaded']}/{agg['v2_maps_count']} PBR · {agg['total_errors']} Errors</div>
      <div class="sub">高度场 AO: {agg['heightfield_uploaded_count']}/{agg['shadow_maps_count']} · qs_shadows=2: {agg['qs_shadows_ok_count']}/{agg['shadow_maps_count']}</div>
    </div>
  </div>
</header>

<div class="controls">
  <div class="ctrl-row">
    <input id="q" type="search" placeholder="搜索代号 / 主题名 / tag / stage_id / shader / 氛围（如 GA-2、WD-8、snow、hist_、水体）..." />
    <select id="sortSel" aria-label="排序方式">
      <option value="order">排序：画廊默认顺序 (#1–#{total_cat})</option>
      <option value="dleg_asc">排序：Δ vs Legacy 最优优先</option>
      <option value="dleg_desc">排序：Δ vs Legacy 最差优先（调优队列）</option>
      <option value="v2_asc">排序：v2 MAE 从低到高</option>
      <option value="v2_desc">排序：v2 MAE 从高到低</option>
      <option value="leg_desc">排序：Legacy MAE 从高到低</option>
      <option value="lights_desc">排序：局部灯数量从多到少</option>
    </select>
    <span class="result-count" id="visCount">显示 {agg['captured_total_count']} / {total_cat} 项</span>
  </div>
  <div class="ctrl-row" id="statusRow">
    <span class="ctrl-label">状态</span>
    <button class="fbtn {'active' if default_status == 'all' else ''}" data-status="all">全部 ({total_cat})</button>
    <button class="fbtn {'active' if default_status == 'captured' else ''}" data-status="captured">已实机 ({agg['captured_total_count']})</button>
    <button class="fbtn" data-status="v2_shadows">Tier 1+2 阴影 ({agg['shadow_maps_count']})</button>
    <button class="fbtn" data-status="v2_pbr">仅 PBR 待补阴影 ({agg['pbr_only_count']})</button>
    <button class="fbtn" data-status="wins">胜出 Legacy ({agg['wins_vs_legacy']})</button>
    <button class="fbtn" data-status="regressions">待调优 Δ≥+1.5 ({agg['regressions_vs_legacy']})</button>
    <button class="fbtn" data-status="pending">待捕获 ({agg['pending_count']})</button>
  </div>
  <div class="ctrl-row" id="moodRow">
    <span class="ctrl-label">氛围</span>
    {''.join(mood_btns)}
  </div>
  <div class="ctrl-row" id="catRow">
    <span class="ctrl-label">类别</span>
    {''.join(cat_btns)}
  </div>
</div>

<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th class="num">#</th>
        <th>关卡</th>
        <th>主题</th>
        <th>渲染状态</th>
        <th>氛围 Mood</th>
        <th class="num">Legacy MAE</th>
        <th class="num">最新 v2 MAE</th>
        <th class="num">Δ vs 旧版</th>
        <th class="num">阴影收益</th>
        <th class="num">Exposure</th>
        <th class="num">局部灯</th>
        <th class="num">Errors</th>
      </tr>
    </thead>
    <tbody id="summaryTbody">
      {''.join(table_rows)}
    </tbody>
  </table>
</div>

<main id="cardsRoot">
{''.join(cards_html)}
</main>

<div class="lightbox" id="lb" onclick="this.classList.remove('open')">
  <img id="lb-img" src="" alt="zoom" />
  <div class="lightbox-cap" id="lb-cap"></div>
</div>
<script>
let curStatus = '{default_status}';
let curMood = 'all';
let curCat = 'all';
const qInput = document.getElementById('q');
const sortSel = document.getElementById('sortSel');
const tbody = document.getElementById('summaryTbody');
const cardsRoot = document.getElementById('cardsRoot');
const visCount = document.getElementById('visCount');
const totalCatalog = {total_cat};

function matchesFilters(el, q) {{
  const st = el.dataset.status || '';
  const cap = el.dataset.captured === '1';
  const win = el.dataset.win === '1';
  const reg = el.dataset.reg === '1';
  const mood = el.dataset.mood || '';
  const cats = (el.dataset.cats || '').split(',');
  const hay = el.dataset.search || '';

  let okSt = true;
  if (curStatus === 'captured') okSt = cap;
  else if (curStatus === 'v2_shadows') okSt = st === 'v2_shadows';
  else if (curStatus === 'v2_pbr') okSt = st === 'v2_pbr';
  else if (curStatus === 'wins') okSt = win;
  else if (curStatus === 'regressions') okSt = reg;
  else if (curStatus === 'pending') okSt = !cap;

  const okMood = curMood === 'all' || mood === curMood;
  const okCat = curCat === 'all' || cats.includes(curCat);
  const okQ = !q || hay.includes(q);
  return okSt && okMood && okCat && okQ;
}}

function sortValue(el, mode) {{
  if (mode === 'order') return parseFloat(el.dataset.order || '0');
  if (mode === 'dleg_asc') return parseFloat(el.dataset.dleg || '9999');
  if (mode === 'dleg_desc') {{
    const v = parseFloat(el.dataset.dleg || '9999');
    return v >= 9000 ? 9999 : -v;
  }}
  if (mode === 'v2_asc') return parseFloat(el.dataset.v2mae || '9999');
  if (mode === 'v2_desc') {{
    const v = parseFloat(el.dataset.v2mae || '9999');
    return v >= 9000 ? 9999 : -v;
  }}
  if (mode === 'leg_desc') {{
    const v = parseFloat(el.dataset.legmae || '9999');
    return v >= 9000 ? 9999 : -v;
  }}
  if (mode === 'lights_desc') {{
    const v = parseFloat(el.dataset.lights || '-1');
    return v < 0 ? 9999 : -v;
  }}
  return parseFloat(el.dataset.order || '0');
}}

function applySortAndFilter() {{
  const q = qInput.value.trim().toLowerCase();
  const sm = sortSel.value;

  const rows = Array.from(tbody.querySelectorAll('tr'));
  rows.sort((a, b) => sortValue(a, sm) - sortValue(b, sm));
  let shown = 0;
  for (const r of rows) {{
    const ok = matchesFilters(r, q);
    r.classList.toggle('hidden', !ok);
    if (ok) shown += 1;
    tbody.appendChild(r);
  }}

  const cards = Array.from(cardsRoot.querySelectorAll('section.card'));
  cards.sort((a, b) => sortValue(a, sm) - sortValue(b, sm));
  for (const c of cards) {{
    c.classList.toggle('hidden', !matchesFilters(c, q));
    cardsRoot.appendChild(c);
  }}
  visCount.textContent = `显示 ${{shown}} / ${{totalCatalog}} 项`;
}}

document.querySelectorAll('#statusRow .fbtn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('#statusRow .fbtn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    curStatus = btn.dataset.status;
    applySortAndFilter();
  }});
}});
document.querySelectorAll('#moodRow .fbtn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('#moodRow .fbtn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    curMood = btn.dataset.mood;
    applySortAndFilter();
  }});
}});
document.querySelectorAll('#catRow .fbtn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('#catRow .fbtn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    curCat = btn.dataset.cat;
    applySortAndFilter();
  }});
}});
qInput.addEventListener('input', applySortAndFilter);
sortSel.addEventListener('change', applySortAndFilter);
applySortAndFilter();

document.querySelectorAll('figure img').forEach(img => {{
  img.addEventListener('click', () => {{
    document.getElementById('lb-img').src = img.src;
    const fig = img.closest('figure');
    const cap = fig && fig.querySelector('figcaption') ? fig.querySelector('figcaption').textContent : img.alt;
    const h2 = img.closest('section.card') && img.closest('section.card').querySelector('h2');
    document.getElementById('lb-cap').textContent = (h2 ? h2.textContent.split('—')[0].trim() + ' · ' : '') + cap;
    document.getElementById('lb').classList.add('open');
  }});
}});
document.addEventListener('keydown', e => {{
  if (e.key === 'Escape') document.getElementById('lb').classList.remove('open');
}});
</script>
</body>
</html>
"""


def _sync_shadows_ab(captured_entries: list[dict[str, Any]], total_catalog: int) -> list[dict[str, Any]]:
    """Sync `shadows_ab_results.json` and `shadows_ab.html` from latest Core-18 captures."""
    core_ab: list[dict[str, Any]] = []
    for m in captured_entries:
        if (m.get("lighting_summary") or {}).get("source_module") != "seed_core":
            continue
        if not m.get("has_shadows_v2"):
            continue
        imgs = m.get("images") or {}
        if not (imgs.get("vanilla") and imgs.get("legacy") and imgs.get("preshadow") and imgs.get("v2_shadows")):
            continue
        mae = m["mae"]
        rgb = m["rgb"]
        rt = m["runtime"]
        core_ab.append(
            {
                "tag": m["tag"],
                "code": m["code"],
                "stage_id": m["stage_id"],
                "name": m["name"],
                "mae_legacy": mae["legacy"],
                "mae_preshadow": mae["preshadow"],
                "mae_shadows": mae["v2"],
                "delta_vs_legacy": mae["delta_vs_legacy"],
                "delta_vs_preshadow": mae["delta_vs_preshadow"],
                "rgb_vanilla": rgb["vanilla"],
                "rgb_preshadow": rgb.get("preshadow"),
                "rgb_shadows": rgb["v2"],
                "images": {
                    "vanilla": imgs["vanilla"],
                    "legacy": imgs["legacy"],
                    "preshadow": imgs["preshadow"],
                    "v2_shadows": imgs["v2_shadows"],
                },
                "runtime": {
                    "build_ms": rt.get("build_ms", 0.0),
                    "primary_shader": rt.get("primary_shader", ""),
                    "lighting_renderer": rt.get("lighting_renderer", ""),
                    "realtime_shader_loaded": bool(rt.get("realtime_shader_loaded", False)),
                    "local_lights_uploaded": int(rt.get("local_lights_uploaded", 0)),
                    "lighting_exposure": rt.get("lighting_exposure", 1.0),
                    "heightfield_uploaded": bool(rt.get("heightfield_uploaded", False)),
                    "shadow_casters_upgraded": int(rt.get("shadow_casters_upgraded", 0)),
                    "qs_shadows": int(rt.get("qs_shadows", -1)),
                    "qs_shadow_res": int(rt.get("qs_shadow_res", -1)),
                    "qs_shadow_casc": int(rt.get("qs_shadow_casc", -1)),
                    "qs_shadow_dist": rt.get("qs_shadow_dist", -1.0),
                    "cam_depth_mode": int(rt.get("cam_depth_mode", -1)),
                    "hidden_baked_renderers": int(rt.get("hidden_baked_renderers", 0)),
                    "preserved_bg_renderers": int(rt.get("preserved_bg_renderers", 0)),
                    "active_directional_lights": int(rt.get("active_directional_lights", 0)),
                    "errors": rt.get("errors", []),
                },
            }
        )

    if not core_ab:
        return []

    (OUT_DIR / "shadows_ab_results.json").write_text(
        json.dumps(
            {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "maps": core_ab},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    n = len(core_ab)
    mean_leg = round(sum(r["mae_legacy"] for r in core_ab) / n, 2)
    pre_vals = [r["mae_preshadow"] for r in core_ab if r["mae_preshadow"] is not None]
    mean_pre = round(sum(pre_vals) / len(pre_vals), 2) if pre_vals else 0.0
    mean_sh = round(sum(r["mae_shadows"] for r in core_ab) / n, 2)
    wins_leg = sum(1 for r in core_ab if r["mae_shadows"] < r["mae_legacy"])
    wins_pre = sum(
        1
        for r in core_ab
        if r["mae_preshadow"] is not None and r["mae_shadows"] < r["mae_preshadow"]
    )
    total_errs = sum(len(r["runtime"].get("errors") or []) for r in core_ab)

    cards: list[str] = []
    for r in core_ab:
        tag = html.escape(r["tag"])
        rt = r["runtime"]
        imgs = r["images"]
        dp = r["delta_vs_preshadow"]
        dp_str = _fmt_delta(dp)
        dp_cls = "good" if (dp is not None and dp <= 0) else "warn"
        dl_cls = "good" if r["delta_vs_legacy"] <= 0 else "warn"
        cards.append(
            f"""        <section class="card" id="ab-{tag}">
          <div class="card-head">
            <div>
              <h2>{html.escape(r['code'])} · {html.escape(r['name'])}</h2>
              <div class="meta">
                <code>{html.escape(r['stage_id'])}</code> ·
                Shader: <code>{html.escape(rt['primary_shader'])}</code> ·
                Exposure: <b>{rt['lighting_exposure']}</b> ·
                Local Lights: <b>{rt['local_lights_uploaded']}</b> ·
                Heightfield AO: <b>{'ON' if rt['heightfield_uploaded'] else 'OFF'}</b> ·
                qs_shadows: <b>{rt['qs_shadows']}</b> ·
                Errors: <b>{len(rt['errors'])}</b>
              </div>
            </div>
            <div class="badges">
              <span class="badge {dl_cls}">Δ vs Legacy: {r['delta_vs_legacy']:+.2f}</span>
              <span class="badge {dp_cls}">Δ vs Pre-Shadow v2: {dp_str}</span>
            </div>
          </div>
          <div class="grid4">
            <figure>
              <figcaption>1. 官方原版 Vanilla · RGB {r['rgb_vanilla']}</figcaption>
              <img src="{html.escape(imgs['vanilla'])}" loading="lazy" decoding="async" alt="{tag} vanilla" />
            </figure>
            <figure>
              <figcaption>2. 旧版 scene_native · MAE <b>{r['mae_legacy']:.2f}</b></figcaption>
              <img src="{html.escape(imgs['legacy'])}" loading="lazy" decoding="async" alt="{tag} legacy" />
            </figure>
            <figure>
              <figcaption>3. 重构 v2（旧版无新阴影）· MAE <b>{_fmt_num(r['mae_preshadow'])}</b></figcaption>
              <img src="{html.escape(imgs['preshadow'])}" loading="lazy" decoding="async" alt="{tag} preshadow" />
            </figure>
            <figure class="hi">
              <figcaption>4. 重构 v2 + Tier 1&amp;2 阴影/新冰面 PBR · MAE <b>{r['mae_shadows']:.2f}</b></figcaption>
              <img src="{html.escape(imgs['v2_shadows'])}" loading="lazy" decoding="async" alt="{tag} v2 shadows" />
            </figure>
          </div>
        </section>"""
        )

    ab_html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>明日方舟自定义地图 v2 · Core-{n} Tier 1+2 实时阴影与高度场 AO 对比</title>
<style>
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans CJK SC", sans-serif; background: #0d1117; color: #e6edf3; }}
  header {{ position: static; padding: 20px 28px; border-bottom: 1px solid #30363d; background: #161b22; }}
  header h1 {{ margin: 0 0 8px 0; font-size: 22px; }}
  header p {{ margin: 4px 0; color: #8b949e; font-size: 14px; }}
  .nav {{ margin-top: 12px; display: flex; gap: 12px; flex-wrap: wrap; }}
  .nav a {{ display: inline-block; padding: 6px 12px; border-radius: 8px; background: #1f6feb; color: #fff; text-decoration: none; font-weight: 600; font-size: 13px; }}
  .nav a:hover {{ background: #388bfd; }}
  main {{ padding: 20px 28px 40px; display: flex; flex-direction: column; gap: 20px; }}
  .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 10px; padding: 16px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 12px; flex-wrap: wrap; }}
  .card-head h2 {{ margin: 0 0 4px 0; font-size: 17px; }}
  .meta {{ color: #8b949e; font-size: 13px; }}
  .meta b {{ color: #e6edf3; }}
  .meta code {{ background: #0d1117; padding: 1px 5px; border-radius: 4px; color: #79c0ff; }}
  .badges {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .badge {{ padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }}
  .badge.good {{ background: #163822; color: #3fb950; border: 1px solid #2ea043; }}
  .badge.warn {{ background: #3b1b1e; color: #f85149; border: 1px solid #da3633; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }}
  @media (max-width: 1200px) {{ .grid4 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
  @media (max-width: 720px) {{ .grid4 {{ grid-template-columns: repeat(1, minmax(0, 1fr)); }} }}
  figure {{ margin: 0; background: #0d1117; border: 1px solid #21262d; border-radius: 8px; overflow: hidden; }}
  figure.hi {{ border-color: #388bfd; }}
  img {{ width: 100%; display: block; cursor: zoom-in; }}
  figcaption {{ padding: 6px 8px; font-size: 12px; color: #c9d1d9; border-bottom: 1px solid #21262d; }}
  figure.hi figcaption {{ color: #79c0ff; font-weight: 600; }}
  .lightbox {{ display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.90); z-index: 9999; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 20px; }}
  .lightbox.open {{ display: flex; }}
  .lightbox img {{ max-width: 95vw; max-height: 88vh; width: auto; border-radius: 8px; border: 1px solid #30363d; cursor: zoom-out; }}
  .lightbox-cap {{ color: #e6edf3; font-size: 14px; font-weight: 600; }}
</style>
</head>
<body>
<header>
  <h1>Core-{n} · Tier 1+2 实时阴影与新冰面/金属 PBR A/B 对比</h1>
  <p>
    Tier 1：4 级联 VeryHigh 实时方向光阴影 + 65u 视锥 + 9-tap PCF 软阴影 + 阴影冷调环境压暗；
    Tier 2：纯 C++20 实时 128×128 GPU 高度场贴图（Contact AO + Macro AO + 局部灯 5 步挡墙 Raymarch）+ Fresnel 半球 IBL。
  </p>
  <p>
    <b>Core-{n} 均值 MAE</b>：旧版 scene_native <b>{mean_leg:.2f}</b> ｜ 重构 v2（无新阴影）<b>{mean_pre:.2f}</b> ｜ <b>重构 v2 + Tier 1&amp;2 实时阴影 {mean_sh:.2f}</b>
    （Δ vs 旧版 <b>{mean_sh - mean_leg:+.2f}</b> [{wins_leg}/{n} 胜出]，Δ vs 无新阴影 <b>{mean_sh - mean_pre:+.2f}</b> [{wins_pre}/{n} 提升]，Errors: <b>{total_errs}</b>）
  </p>
  <div class="nav">
    <a href="index.html">← 返回全 {total_catalog} 主题完整 v2 总览画廊</a>
    <a href="/editor/">🛠 交互式地图编辑器 (/editor/) →</a>
    {'<a href="original_maps.html">查看 8 张原创跨主题地图 + 12 生态零宿主展示 →</a>' if (OUT_DIR / "original_maps.html").is_file() else ''}
    {'<a href="mechanics_demo.html">查看全游功能机制 &amp; 导演系统/实时地块变换 43+1 实机基准展厅 (90 图) →</a>' if (OUT_DIR / "mechanics_demo.html").is_file() else ''}
  </div>
</header>
<main>
{''.join(cards)}
</main>
<div class="lightbox" id="lb" onclick="this.classList.remove('open')">
  <img id="lb-img" src="" alt="zoom" />
  <div class="lightbox-cap" id="lb-cap"></div>
</div>
<script>
document.querySelectorAll('figure img').forEach(img => {{
  img.addEventListener('click', () => {{
    document.getElementById('lb-img').src = img.src;
    const fig = img.closest('figure');
    const cap = fig && fig.querySelector('figcaption') ? fig.querySelector('figcaption').textContent : img.alt;
    const h2 = img.closest('section.card') && img.closest('section.card').querySelector('h2');
    document.getElementById('lb-cap').textContent = (h2 ? h2.textContent.trim() + ' · ' : '') + cap;
    document.getElementById('lb').classList.add('open');
  }});
}});
document.addEventListener('keydown', e => {{
  if (e.key === 'Escape') document.getElementById('lb').classList.remove('open');
}});
</script>
</body>
</html>
"""
    (OUT_DIR / "shadows_ab.html").write_text(ab_html, encoding="utf-8")
    return core_ab


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    all_entries, captured_entries = _load_all_records()
    summary = _build_summary(all_entries, captured_entries)
    core_ab = _sync_shadows_ab(captured_entries, summary["aggregate"]["total_catalog_themes"])
    (OUT_DIR / "results.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (OUT_DIR / "index.html").write_text(
        _render_html(all_entries, summary),
        encoding="utf-8",
    )
    agg = summary["aggregate"]
    print(
        f"Published unified {agg['v2_maps_count']}/{agg['total_catalog_themes']} gallery "
        f"(+{agg['legacy_regression_count']} legacy reg, {agg['shadow_maps_count']} Tier1&2 shadows): "
        f"MAE {agg['mean_legacy_mae']} -> {agg['mean_v2_mae']} ({agg['mean_delta_vs_legacy']:+.2f}, "
        f"{agg['wins_vs_legacy']}/{agg['v2_maps_count']} wins [{agg['win_rate_pct']}%]) | "
        f"Core-{len(core_ab)} A/B: {agg['core_ab_legacy_mae']} -> {agg['core_ab_preshadow_mae']} -> {agg['core_ab_v2_mae']} "
        f"(Δpre={agg['core_ab_delta_vs_preshadow']:+.2f}) | errors={agg['total_errors']}"
    )


if __name__ == "__main__":
    main()
