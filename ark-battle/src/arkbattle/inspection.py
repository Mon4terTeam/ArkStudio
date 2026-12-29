"""Pure battlefield inspection & timeline formatting helpers (zero I/O or TCP coupling)."""

from __future__ import annotations

from typing import Any


def render_ascii_map(map_data: dict[str, Any]) -> str:
    """Render an AI-friendly coordinate ASCII grid of the battlefield."""
    width = int(map_data["width"])
    height = int(map_data["height"])
    by_rc = {(int(t["row"]), int(t["col"])): t for t in map_data.get("tiles", [])}

    def sym(t: dict[str, Any] | None) -> str:
        if t is None:
            return "??"
        occ = t.get("occupied_uid")
        if occ is not None:
            return "OO"
        tk = str(t.get("tile_key") or "")
        if t.get("is_start"):
            return "SS"
        if t.get("is_end"):
            return "EE"
        if tk == "tile_hole":
            return "HH"
        if tk == "tile_healing":
            return "+M" if t.get("buildable_type") == "MELEE" else "+R"
        if tk == "tile_infection":
            return "!M" if t.get("buildable_type") == "MELEE" else "!R"
        bt = t.get("buildable_type")
        if bt == "MELEE":
            return ".M"
        if bt == "RANGED":
            return "^R"
        if bt == "ALL":
            return "*A"
        pm = t.get("passable_mask")
        if pm in ("WALK_ONLY", "ALL"):
            return ".."
        return "##"

    header = "     " + " ".join(f"{c:2d}" for c in range(width))
    lines = [header]
    # Top visual row is height-1 down to 0
    for r in range(height - 1, -1, -1):
        row_cells = [sym(by_rc.get((r, c))) for c in range(width)]
        lines.append(f"r={r:2d} " + " ".join(row_cells))
    lines.append(
        "Legend: .M=Melee ^R=Ranged *A=All ..=WalkUnbuildable ##=Wall/Forbid "
        "SS=RedSpawn EE=BlueExit HH=Hole +M/+R=HealTile !M/!R=Originium OO=Occupied"
    )
    return "\n".join(lines)


def render_range_ascii_map(
    map_data: dict[str, Any],
    range_data: dict[str, Any],
    state_data: dict[str, Any] | None = None,
) -> str:
    """Overlay a unit's live attack/skill range onto the coordinate ASCII battlefield map."""
    width = int(map_data["width"])
    height = int(map_data["height"])
    by_rc = {(int(t["row"]), int(t["col"])): t for t in map_data.get("tiles", [])}
    cur_set = {(int(t["row"]), int(t["col"])) for t in range_data.get("tiles", [])}
    sk_set = {(int(t["row"]), int(t["col"])) for t in range_data.get("skill_tiles", [])}
    gpos = range_data.get("grid_pos") or {}
    self_rc = (int(gpos["row"]), int(gpos["col"])) if "row" in gpos and "col" in gpos else None

    enemy_rcs: set[tuple[int, int]] = set()
    ally_rcs: set[tuple[int, int]] = set()
    if state_data:
        for e in state_data.get("enemies", []):
            gp = e.get("grid_pos")
            if gp:
                enemy_rcs.add((int(gp["row"]), int(gp["col"])))
        for c in state_data.get("characters", []):
            gp = c.get("grid_pos")
            if gp:
                ally_rcs.add((int(gp["row"]), int(gp["col"])))

    def sym(r: int, c: int) -> str:
        rc = (r, c)
        if rc == self_rc:
            return "@@"
        if rc in cur_set:
            if rc in enemy_rcs:
                return "E*"
            if rc in ally_rcs:
                return "C*"
            return "**"
        if rc in sk_set:
            return "++"
        t = by_rc.get(rc)
        if t is None:
            return "??"
        tk = str(t.get("tile_key") or "")
        if t.get("is_start"):
            return "SS"
        if t.get("is_end"):
            return "EE"
        if tk == "tile_hole":
            return "HH"
        bt = t.get("buildable_type")
        if bt == "MELEE":
            return ".M"
        if bt == "RANGED":
            return "^R"
        if bt == "ALL":
            return "*A"
        return ".." if t.get("passable_mask") in ("WALK_ONLY", "ALL") else "##"

    header = "     " + " ".join(f"{c:2d}" for c in range(width))
    lines = [
        f"Range of {range_data.get('id')} (uid={range_data.get('uid')}, pos={self_rc}, "
        f"dir={range_data.get('direction')}, in_skill={range_data.get('in_skill')}, tiles={len(cur_set)})",
        header,
    ]
    for r in range(height - 1, -1, -1):
        lines.append(f"r={r:2d} " + " ".join(sym(r, c) for c in range(width)))
    lines.append("Legend: @@=Unit **=InRange E*=EnemyInRange C*=AllyInRange ++=SkillOnlyRange")
    return "\n".join(lines)


def summarize_enemy_timeline(
    trace_events: list[dict[str, Any]],
    frame_log: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build a concise per-enemy lifecycle summary (spawn/states/death/damage sources) for AI debugging."""
    info: dict[int, dict[str, Any]] = {}
    for row in frame_log:
        f = int(row["f"])
        for er in row.get("enemies", []):
            uid = int(er[0])
            hp, x, y, st, alive = float(er[1]), float(er[3]), float(er[4]), int(er[5]), int(er[6])
            freason = str(er[7]) if len(er) > 7 else "NONE"
            rec = info.setdefault(
                uid,
                {
                    "uid": uid,
                    "first_frame": f,
                    "start_pos": [round(x, 2), round(y, 2)],
                    "last_alive_frame": f,
                    "last_alive_pos": [round(x, 2), round(y, 2)],
                    "states": set(),
                    "death": None,
                },
            )
            rec["states"].add(st)
            if alive == 1:
                rec["last_alive_frame"] = f
                rec["last_alive_pos"] = [round(x, 2), round(y, 2)]
            elif rec["death"] is None:
                rec["death"] = {
                    "frame": f,
                    "pos": [round(x, 2), round(y, 2)],
                    "hp": round(hp, 1),
                    "reason": freason,
                }

    dmg_by_tgt: dict[int, dict[str, float]] = {}
    ep_by_tgt: dict[int, dict[str, float]] = {}
    for ev in trace_events:
        tgt = ev.get("target")
        if not tgt:
            continue
        tuid = int(tgt["uid"])
        src = ev["source"]["id"] if ev.get("source") else "none"
        val = float(ev.get("value") or 0.0)
        if ev.get("kind") == "damage":
            bucket = dmg_by_tgt.setdefault(tuid, {})
            bucket[src] = round(bucket.get(src, 0.0) + val, 1)
        elif ev.get("kind") == "ep_damage":
            bucket = ep_by_tgt.setdefault(tuid, {})
            bucket[src] = round(bucket.get(src, 0.0) + val, 1)

    out: list[dict[str, Any]] = []
    for uid, rec in sorted(info.items()):
        out.append(
            {
                "uid": uid,
                "first_frame": rec["first_frame"],
                "start_pos": rec["start_pos"],
                "last_alive_frame": rec["last_alive_frame"],
                "last_alive_pos": rec["last_alive_pos"],
                "states": sorted(rec["states"]),
                "death": rec["death"],
                "damage_by": dmg_by_tgt.get(uid, {}),
                "ep_damage_by": ep_by_tgt.get(uid, {}),
            }
        )
    return out


__all__ = [
    "render_ascii_map",
    "render_range_ascii_map",
    "summarize_enemy_timeline",
]
