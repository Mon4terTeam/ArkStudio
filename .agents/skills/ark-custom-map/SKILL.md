---
name: ark-custom-map
description: Create, inspect, edit, validate, render 3D previews, playtest, and export Arknights 2.8.01 custom maps (EditorProject JSON) via the SSOT `ark-battle map` CLI and `ark-battle mcp` tools.
---

# Ark Custom Map — How-to-Build Technical Manual

Use this skill whenever creating, importing, modifying, debugging, rendering, playtesting, or exporting a custom Arknights map in ArkStudio.

---

## 1. Architecture & Single Source of Truth (SSOT)

- **Canonical storage**: Every editable map is stored as an `EditorProject` JSON file under `ark-battle/state/editor_projects/<name>.json`.
- **Web Editor parity**: `ark-battle map ...` CLI, `ark-battle mcp` (`map_*` tools), and the Web Map Editor (`python -m map_editor.server`) all read/write the exact same `EditorProject` JSON and compile through `map_editor.project.compile_project` (zero duplicate schemas).
- **4-Layer data layout**:
  1. **Layer 1 (Visual / Terrain)**: `width`, `height`, `theme_id`, `mounted_themes`, `scene_mode` (`"native"` | `"custom"`), `tiles[]`, `surface_overrides`, `tile_surface_overrides`, `brushes[]`, `props[]`, `waters[]`, `lights[]`, `lighting`.
  2. **Layer 2 (Control / Mechanics)**: `components.camera`, `components.vision`, `traps[]`, `token_cards[]`, `regions{}`, `visual_layers[]`, `vars{}`, `director[]`.
  3. **Layer 3 (Enemies / Routes / Waves)**: `custom_manifests[]`, `enemies[]`, `routes[]`, `extra_routes[]`, `waves[]`, `branches{}`.
  4. **Layer 4 (Affixes / Level Options)**: `affixes[]`, `level_options`.
- **Scene routing**:
  - Imported official stages start in `scene_mode: "native"` (loads the official Unity scene directly when terrain/visuals are untouched).
  - Pure custom maps or terrain/theme-edited maps use `scene_mode: "custom"` (Zero-Shell `empty_scene` compiled into `map_config` + `level_doc`).

---

## 2. Standard CLI & MCP Tool Reference

Every tool is exposed identically via CLI (`ark-battle/bin/ark-battle map ...`) and MCP (`ark-battle/bin/ark-battle mcp`, tool names `map_*`).

| MCP Tool | CLI Command | Purpose |
|---|---|---|
| `map_list` | `ark-battle map list` | List saved projects and starter templates |
| `map_search_assets` | `ark-battle map search <kind> [query] [--theme T] [--enemy-id ID] [--limit N]` | Query valid IDs (`themes`, `tiles`, `surfaces`, `brushes`, `props`, `waters`, `traps`, `enemies`, `affix_templates`, `rune_keys`, `stages`, `crisis_stages`) |
| `map_inspect` | `ark-battle map inspect <name> [--sections s1,s2]` | Compact summary (ASCII map, route reachability & distance, wave/branch timelines, Director rules, affixes, validation) + optional raw sections |
| `map_create` | `ark-battle map create <name> [--width W --height H --theme T --camera C --vision V]` | Create and save a new `EditorProject` |
| `map_import_official` | `ark-battle map import <stage_id> [--name N --theme T]` | Losslessly import an official or Crisis Contract stage |
| `map_edit_terrain` | `ark-battle map edit-terrain <name> <ops_json_or_file>` | Apply Layer-1 terrain/visual/camera/vision patch ops |
| `map_edit_mechanics` | `ark-battle map edit-mechanics <name> <ops_json_or_file>` | Apply Layer-2 & Layer-4 mechanics/director/affixes patch ops |
| `map_edit_routes` | `ark-battle map edit-routes <name> <ops_json_or_file>` | Edit `routes[]` or `extra_routes[]` (`stops[]` shorthand or raw `checkpoints[]`) |
| `map_edit_waves` | `ark-battle map edit-waves <name> <ops_json_or_file>` | Edit `enemies[]`, `custom_manifests[]`, `waves[]`, `branches{}` |
| `map_validate` | `ark-battle map validate <name> [--difficulty NORMAL\|FOUR_STAR] [--affixes a,b]` | Full 2.8.01 compilation, route reachability, hints & 3-tier hashes |
| `map_render_preview` | `ark-battle map render <name> [--force-reload] [--server-url URL]` | Render multi-view 3D PNGs (reuses running warm `map_editor.server` if reachable) |
| `map_playtest` | `ark-battle map playtest <name> [--mode dry_run\|smoke] [--frames 300] [--squad-json ...]` | Run launch preflight (`dry_run`) or headless 30Hz smoke test (`smoke`) |
| `map_export_bundle` | `ark-battle map export <name> [--out-name N]` | Export Windows-portable standalone bundle to `ark-battle/exports/custom_maps/` |

---

## 3. Patch Operations & 2.8.01 Data Contracts

### 3.1 Coordinates & Base Tiles (`map_edit_terrain`)
- Grid origin `(row=0, col=0)` is **bottom-left**; `row` increases upward (`0 .. height-1`), `col` increases rightward (`0 .. width-1`).
- Standard `tile_key` values: `tile_road` (lowland melee), `tile_floor` (lowland unbuildable), `tile_wall` (highland ranged), `tile_forbidden` (highland unbuildable), `tile_start` (ground red gate), `tile_flystart` (air red gate), `tile_end` (blue gate), `tile_hole`, `tile_empty` (void), `tile_deepwater`.
- Bitmasks: `height_type` (`0=LOWLAND, 1=HIGHLAND`), `buildable_type` (`0=NONE, 1=MELEE, 2=RANGED, 3=ALL`), `passable_mask` (`0=NONE, 1=WALK, 2=FLY, 3=ALL`).
- Supported `ops[]`:
  - `{"op": "resize", "width": 14, "height": 8}`
  - `{"op": "set_theme", "theme_id": "act31side", "mounted_themes": ["rogue5_4-3"], "reset_lighting": true}`
  - `{"op": "set_scene_mode", "scene_mode": "custom"}`
  - `{"op": "fill_rect", "r0": 1, "c0": 1, "r1": 5, "c1": 10, "tile_key": "tile_road"}`
  - `{"op": "set_tiles", "tiles": [{"row": 3, "col": 0, "tile_key": "tile_start"}, {"row": 3, "col": 11, "tile_key": "tile_end"}]}`
  - `{"op": "set_surface_override", "slot": "lowland_road", "theme_id": "act16side", "source_slot": "lowland_road"}`
  - `{"op": "set_brushes" | "add_brushes" | "clear_brushes", "brushes": [...]}`
  - `{"op": "set_props" | "add_props" | "remove_props", ...}`
  - `{"op": "set_waters" | "add_water" | "remove_water", ...}`
  - `{"op": "set_lights", "lights": [...]}` / `{"op": "set_lighting", "patch": {"exposure": 1.35}}`
  - `{"op": "set_camera", "camera": {"type": "scripted_move", "origin_offset": [-8.5, -0.88, -1.72], "move_time": 3.5}}` (or `view_mode: "auto"|"default"|"medium"|"max"|"ultimate"|"up"|"custom"`, `view_pos`, `fov`)
  - `{"op": "set_vision", "mode": "none" | "night" | "pollute" | "fog" | "sight" | "night+pollute"}`

### 3.2 Mechanics, Director & Affixes (`map_edit_mechanics`)
- Supported `ops[]`:
  - `set_traps` / `add_trap` (`{"trap_id", "row", "col", "direction": "UP|RIGHT|DOWN|LEFT", "alias", "hidden", "skill_index", "main_skill_lvl"}`) / `remove_trap`
  - `set_region` (`{"name", "region": {"rects": [[r0,c0,r1,c1]], "tiles": [[r,c]]}}`) / `remove_region`
  - `set_visual_layers`, `set_vars`, `set_level_options` (`initialCost`, `maxCost`, `maxLifePoint`, `characterLimit`, `moveMultiplier`, `bgmEvent`)
  - `set_director` / `upsert_director_rule` / `remove_director_rule`
  - `set_affixes` / `upsert_affix` / `remove_affix` / `toggle_affix`
- **Director triggers (`on.event`)**: `battle_start`, `time`, `periodic`, `wave_start`, `wave_clear`, `unit_hp_below`, `unit_phase_change`, `unit_dead`, `var_changed`, `custom_event`.
- **Director actions (`do[].action`)**: `tile.set_state`, `tile.set_tile_type`, `visual_layer.set_active`, `camera.move`, `camera.shake`, `units.clear`, `waves.trigger_branch`, `waves.skip_wave`, `routes.redirect`, `predefined.activate`, `predefined.withdraw`, `audio.play_bgm`, `audio.play_se`, `lighting.set`, `var.set`, `event.emit`.
- **Affix scopes**: `"always"` (active in all modes when `enabled: true`), `"challenge"` (active only in `FOUR_STAR`), `"optional"` (selectable challenge/contract pool with `score` and optional `mutex_group`).

### 3.3 Routes & Checkpoints (`map_edit_routes`)
- Supported `ops[]`: `set_routes`, `add_route`, `update_route`, `remove_route` (set `"is_extra": true` for branch routes in `extra_routes[]`).
- **Preferred `stops[]` shorthand** (automatically builds valid 2.8.01 checkpoints with positional node before paired wait/alert):
  ```json
  {
    "op": "add_route",
    "is_extra": false,
    "route": {
      "motion": "WALK",
      "start": [3, 0],
      "end": [3, 11],
      "stops": [
        {"row": 3, "col": 5, "wait": 4.0, "wait_type": "WAIT_FOR_SECONDS", "alert": true},
        {"row": 5, "col": 8, "type": "PATROL_MOVE"}
      ]
    }
  }
  ```
- Raw `checkpoints[]` enum values: `0=MOVE`, `1=WAIT_FOR_SECONDS`, `2=WAIT_FOR_PLAY_TIME`, `3=WAIT_CURRENT_FRAGMENT_TIME`, `4=WAIT_CURRENT_WAVE_TIME`, `5=DISAPPEAR`, `6=APPEAR_AT_POS`, `7=ALERT`, `8=PATROL_MOVE`, `9=WAIT_BOSSRUSH_WAVE`, `10=MAP_OFFSET_MOVE`, `11=INVALID`.

### 3.4 Enemies, Waves & Branches (`map_edit_waves`)
- Supported `ops[]`:
  - `set_enemies` / `upsert_enemy` (`{"id", "level": 0, "overrides": {...}}`) / `remove_enemy`
  - `add_custom_manifest` / `remove_custom_manifest`
  - `set_waves` / `add_action` / `remove_action`
  - `set_branch` / `remove_branch` / `set_branches`
- `ActionType` values: `0=SPAWN`, `1=PREVIEW_CURSOR`, `2=STORY`, `3=TUTORIAL`, `4=PLAY_BGM`, `5=DISPLAY_ENEMY_INFO`, `6=ACTIVATE_PREDEFINED`, `7=PLAY_OPERA`, `8=TRIGGER_PREDEFINED`, `9=BATTLE_EVENTS`, `10=WITHDRAW_PREDEFINED`, `11=DIALOG`, `12=SHOW_ALL_HIDDEN_CARDS`, `13=EMPTY`.
- `add_action` and `set_waves` / `set_branch` automatically register referenced enemy IDs into `enemies[]` and custom enemy manifest paths into `custom_manifests[]`.

---

## 4. 2.8.01 Engine Gotchas (Mandatory Constraints)

1. **`checkpoints[0]` NRE guard**: The first checkpoint in any non-empty `checkpoints[]` MUST be a movement type (`0=MOVE`, `8=PATROL_MOVE`, `10=MAP_OFFSET_MOVE`), otherwise 2.8.01 `Route.GetDistToFinal()` throws `NullReferenceException`. `map_edit_routes` rejects invalid first checkpoints.
2. **`waves.skip_wave` scope**: Calls `Scheduler.SkipCurrentWave()`, which skips **only the currently active `Wave`** (aborting all remaining `Fragments` inside that `Wave`), NOT subsequent entries in `waves[]`. If a phase-transition Director rule must abort all remaining Phase-1 spawns on Boss death, place all Phase-1 fragments inside a single `Wave` (`waves[0]`).
3. **`waves.trigger_branch` advances 1 phase per call**: Calls `Scheduler.TryMoveNextBranch(branch, loop)`. Putting multiple `phases[]` in one branch requires triggering `waves.trigger_branch` once per phase; alternatively split into separate branches per trigger event. Branch `SPAWN`/`PREVIEW_CURSOR` actions ALWAYS index `extra_routes[]` (`useExtraRoute: true`).
4. **`unit_hp_below` substring matching**: In `LevelDirector`, `on.unit` matches by exact ID OR substring (`"enemy_boss_leizi2"` matches `"enemy_boss_leizi2_p2"`). Guard multi-phase rules with `if: [{"var": "phase", "op": "eq", "value": 1}]` and set `phase` via `var.set` on phase transition and `unit_dead`.
5. **`hiddenGroup` pairing**: Every non-null `hiddenGroup` referenced in `waves`/`branches` must have a matching `level_hidden_group_enable` or `level_hidden_group_disable` rune in `affixes[]` (otherwise `compile_project` emits a warning and the action will never run).
6. **Custom enemy manifests**: Custom enemies (from `ark-battle/custom_units/exports/**/*.manifest.json`) require their manifest path in `project.custom_manifests[]` AND every spawned/summoned enemy ID registered in `project.enemies[]`.
7. **Native vs Custom scene**: Editing terrain/theme on an imported official stage switches `scene_mode` to `"custom"`; editing only enemies/waves/branches/affixes preserves `scene_mode: "native"`.

---

## 5. Standard Build & Verification Pipeline

1. **Discover valid IDs** — Never invent asset/enemy/trap/rune keys:
   ```bash
   ark-battle/bin/ark-battle map search themes act31
   ark-battle/bin/ark-battle map search enemies 书生
   ark-battle/bin/ark-battle map search traps 阻流阀
   ```
2. **Initialize or inspect project**:
   ```bash
   ark-battle/bin/ark-battle map create my_map --width 12 --height 8 --theme act16side
   # or import an official stage:
   ark-battle/bin/ark-battle map import HS-8 --name hs8_edit
   # inspect existing map without dumping raw JSON:
   ark-battle/bin/ark-battle map inspect my_map
   ```
3. **Author layers via atomic patch ops**:
   ```bash
   ark-battle/bin/ark-battle map edit-terrain my_map terrain_ops.json
   ark-battle/bin/ark-battle map edit-mechanics my_map mech_ops.json
   ark-battle/bin/ark-battle map edit-routes my_map route_ops.json
   ark-battle/bin/ark-battle map edit-waves my_map wave_ops.json
   ```
4. **Static compilation & reachability gate** (require `ok: true`, `errors: []`, `warnings: []`, `unreachable_routes: []`):
   ```bash
   ark-battle/bin/ark-battle map validate my_map
   ark-battle/bin/ark-battle map validate my_map --difficulty FOUR_STAR
   ```
5. **Visual 3D check, runtime smoke test & export**:
   ```bash
   ark-battle/bin/ark-battle map render my_map
   # Open returned views[].path PNGs directly with read_file to inspect terrain/lighting/camera framing.
   ark-battle/bin/ark-battle map playtest my_map --mode dry_run
   ark-battle/bin/ark-battle map playtest my_map --mode smoke --frames 300
   ark-battle/bin/ark-battle map export my_map
   ```
