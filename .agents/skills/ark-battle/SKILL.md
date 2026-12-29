---
name: ark-battle
description: >-
  Run, control, inspect, and debug real Arknights battles dynamically in the Linux-native
  ark-battle sandbox (headless 30Hz deterministic frame stepping, XLua deep inspection,
  structured mechanics tracing, live range overlays, and enemy lifecycle timelines).
  Use this skill whenever dynamically verifying Arknights combat mechanics, testing
  runtime mechanics hypotheses, reproducing operator/enemy/stage interactions, or
  comparing realtime vs fast-mode determinism.
---

# `ark-battle` Dynamic Battle Verification Skill

`ark-battle` runs the real Arknights PC client battle runtime (`GameAssembly.dll` + UnityPlayer under Wine/Xvfb) on Linux with a persistent TCP dev channel (`BattleDevChannel`) and an injected XLua runtime (`__ark_lab`).

- **Binary wrapper**: `ark-battle/bin/ark-battle`
- **Python SDK**: `ark-battle/src/arkbattle/session.py` (`BattleSession`, `run_plan`, `summarize_enemy_timeline`, `render_range_ascii_map`)
- **Python venv**: `ark-battle/.venv/bin/python`
- **Official Operator & Enemy Text/Stat Catalogs** (offline, <50ms lookup, NO Wine needed!):
  - CLI instant lookup: `ark-battle lookup <中文名/ID/技能名>` (e.g., `ark-battle lookup 假日威龙陈`, `ark-battle lookup enemy_1506_patrt`)
  - Full catalogs: `ark-battle/data/operators_catalog.md` (547 operators & tokens, interpolated traits/talents/S1–S3/modules/range grids) & `ark-battle/data/enemies_catalog.md` (2,254 enemies, descriptions/abilities/stats/immunities), plus `.jsonl` counterparts.
  - **ALWAYS run `ark-battle lookup <unit>` BEFORE designing a test** so you never guess an operator's skill range, shield type, SP type, or enemy DEF/MR/immunities from memory!
- **Authoritative `2.8.01` IL2CPP `dump.cs`**: generated from your local `ARKSTUDIO_CLIENT_DIR/GameAssembly.dll` (placed under `docs/mechanics/assets/il2cpp/dump.cs` if available).
- **Reference calibration script**: `ark-battle/examples/calibrate_sandbox.py`
- **Engine pitfalls & debugging deep-dive**: [engine-pitfalls-and-debugging.md](./references/engine-pitfalls-and-debugging.md)

---

## 1. Choose the Right Interface

| Goal | Use | Why |
|---|---|---|
| Interactive exploration, checking a stage/map/range/buff step-by-step | `ark-battle ctl ...` CLI | Persistent background supervisor holds one live battle across shell calls (auto-cleans after idle timeout) |
| Reproducible verification, assertions, A/B testing (`fast` vs `realtime`) | Python `BattleSession` + `run_plan()` | Deterministic frame-indexed scripts, automatic `with`-block cleanup of Wine + Xvfb |
| Visual VFX / Spine / projectile inspection without Windows | `ark-battle record-video` or `s.record_video(...)` / `record_battle_video(...)` | Full-color real-Unity H.264 MP4 + keyframes + HTML5 player via Lavapipe (`bgr0` X11 grab + single-render `step(2, fast)`) |

> **Hard rules**:
> - **NEVER write to `/tmp`** (RAM disk). Put scratch configs/outputs under `ark-battle/state/` or workspace directories.
> - **ALWAYS close sessions**: run `ark-battle ctl stop` after CLI work, or always use `with BattleSession.start(...) as s:` in Python so `wineserver -k` and `Xvfb` are terminated.
> - **Parallel isolated workers (`worker_slot`)**: For concurrent tests, pass `worker_slot="w1"` (or set `ARK_BATTLE_SLOT=w1`) to `BattleSession.start(...)`. Each slot gets its own hardlinked `state/runtimes/<slot>/`, independent `wineprefixes/<slot>/`, auto-allocated Xvfb display (`:96+`), and `LP_NUM_THREADS=2` (~1.22 GiB RAM & ~0.8 CPU core per headless worker; keep concurrent workers `<= 5` to stay well under 50% CPU/RAM). Never share one `worker_slot` across two simultaneous sessions!
> - **Schedule strictly by integer logical frames (`30 Hz`)**, NEVER by wall-clock sleep or `Time.timeScale` turbo.
> - **Official roguelike / stage runes**: `BattleSession.start(...)` natively supports `mode="ROGUELIKE"`, `roguelike={"topic_id": "rogue_5"}`, `rune_packages=[...]`, and direct `stage="Obt/Roguelike/RO5/level_rogue5_4-5"` paths; `sandbox.py` automatically runs `planner.runes()` whenever `LevelData.runes` is present (so `[uc]envsystems.*.ab` loads cleanly).

---

## 2. Quick-Start Workflows

### A. Interactive CLI (`ark-battle ctl`)

```bash
ARK=ark-battle/bin/ark-battle

# 1. Start headless session paused on frame ~1 (supports any official stage code, challenge #, or --custom-level JSON)
$ARK ctl start --stage 7-18 --challenge --operators "能天使,凯尔希,假日威龙陈,泥岩,塑心,调香师" --initial-cost 99

# 2. See the battlefield & exact legal tiles for any card BEFORE deploying
$ARK ctl map --ascii-only
$ARK ctl tiles 假日威龙陈

# 3. Deploy, verify REAL live attack/skill range on the ASCII map, then trigger skills
$ARK ctl deploy 假日威龙陈 4 8 --dir down
$ARK ctl lab sp 假日威龙陈
$ARK ctl skill 假日威龙陈
$ARK ctl range 假日威龙陈 --ascii-only

# 4. Turn on per-frame recorder if you want enemy lifecycle timelines or trajectory debugging
$ARK ctl frame-rec --on --clear

# 5. Advance deterministically by integer logical frames (mode=fast is best-effort zero-overshoot ~30x; mode=realtime is native 1x)
$ARK ctl step --frames 180 --mode fast
# or advance to exact absolute logical frame:
$ARK ctl step --to-frame 360 --mode fast

# 6. Inspect deep state, 4-bucket attributes, events, and enemy lifecycles
$ARK ctl unit 假日威龙陈
$ARK ctl attrs 假日威龙陈 --attrs atk,attack_speed,base_attack_time
$ARK ctl trace --limit 50
$ARK ctl timeline

# 7. ALWAYS stop when finished!
$ARK ctl stop
```

### B. Reproducible Python Script (`BattleSession` + `run_plan`)

```python
import sys
sys.path.insert(0, "ark-battle/src")
from arkbattle import BattleSession, summarize_enemy_timeline

ops = [
    {"id": "温蒂", "phase": 0, "level": 1, "skill_index": 0},
    {"id": "假日威龙陈", "skill_index": 2},
]
plan = {
    15: [("deploy", "温蒂", 5, 8, "right"), ("deploy", "假日威龙陈", 2, 8, "up")],
    25: [("sp", "假日威龙陈", None), ("spawn", "enemy_1007_slime_2", 1, 0)],
    28: [("skill", "假日威龙陈")],
    180: [("inspect", "chen_mid", "假日威龙陈"), ("attrs", "chen_atk", "假日威龙陈", ["atk"])],
}

with BattleSession.start(
    custom_level="ark-battle/examples/custom_patriot_sandbox.json",
    operators=ops,
    seed=123456,
    headless=True,
    pause_on_start=True,
    trace=True,
) as s:
    s.set_cost(99)
    s.frame_recorder(True, clear=True)
    res = s.run_plan(plan, stop_frame=360, mode="fast")
    frame_log = s.read_all_frame_log()
    timeline = summarize_enemy_timeline(res["trace_events"], frame_log)
```

### C. Real-Unity Visual MP4 Recording (Headless Linux, No GPU Needed)

`arkbattle.video` captures real Unity GUI frames from Xvfb via `libX11 XGetImage` (`bgr0` to ignore Unity Spine premultiplied-alpha `alpha=0`) into a persistent `ffmpeg` H.264 pipe using single-render `step(step_sz, mode="fast")`:

```bash
# CLI: record 10s @ 15fps MP4 + keyframes + HTML5 preview player (add --warm to reuse a persistent GUI player in ~3s)
$ARK record-video --warm --custom-enemy enemy_custom_arsenal_arbiter \
  --operators "char_4247_oxi,char_136_hsguma" \
  --duration 10 --fps 15 --size 1280x720 --out-dir ark-battle/exports/video_preview

# Inspect / stop persistent warm players when finished
$ARK warm status
$ARK warm stop --all
```

```python
from arkbattle import BattleSession, record_battle_video

# Composable SDK with persistent warm-player reuse (`warm=True` keeps Wine/Unity/BuffTemplateDB/shaders hot across battles):
with BattleSession.start(..., headless=False, warm=True, window_size=(1280, 720), renderer="vulkan") as s:
    s.step(frames=150, mode="fast", include_trace=False)  # fast-forward setup
    with s.record_video("out.mp4", fps=15, keyframes=[15, 60, 120]) as rec:
        rec.record_seconds(10.0)
    s.screenshot("final_bgr0.png")  # opaque full-color bgr0 PNG
    # Or hot-switch in-place to a different battle/manifest in ~3s:
    s.switch_battle(stage="7-18", operators=["能天使", "星熊"])
```

---

## 3. How to Understand Battle State (Observability Map)

Never guess what happened on the battlefield—query the exact structured view:

| Question you have | Command / SDK Method | What it tells you |
|---|---|---|
| Global DP, life point, frame, hand cards, deployed chars/enemies | `ctl state` / `s.state()` | `frame`, `cost`, `life_point`, `hand[]` (`unique_id`, `char_id`, `cost`, `ready_to_spawn`), `characters[]`, `enemies[]` (`instance_uid`, `grid_pos`, `map_pos`) |
| Terrain layout (`MELEE`/`RANGED`/`HH` hole/`SS` spawn/`EE` exit) | `ctl map --ascii-only` / `s.map()` | Coordinate grid `r=H-1..0`, `c=0..W-1` + per-tile metadata |
| Where can a specific operator or summon token be deployed? | `ctl tiles <card>` / `s.buildable_tiles(card)` | Exact live `Deck.Card.CheckBuildable(tile, true, true, false)` results |
| **What tiles does a deployed unit ACTUALLY cover right now?** | `ctl range <unit> --ascii-only` / `s.unit_range(u)` | Live `IDrawableRange` (`@@`=unit, `**`=in range, `E*`=enemy in range, `++`=skill-only range). **Always run this before assuming range geometry!** |
| Full HP, barrier `es`, `minus_hp`, `shield_to_show`, EP countdown, Abnormal flags, Skill phase/ammo, and Buffs | `ctl unit <target>` / `s.unit_detail(u)` | All 34 attributes (cur+raw+`attack_time`+`entity_move_speed`), `es/max_es`, `minus_hp`, `shield_to_show`, `ep.values[1..5]`, `abnormal.{flags,immunes,antis,combos}`, full `skill`, `buffs[]` (with 5 abnormal masks + 4 `FP[]` arrays + blackboards) |
| **Why is a unit's ATK/DEF/ASPD/MOVE_SPEED this exact number?** | `ctl attrs <target> --attrs atk,def` / `s.attr_breakdown(u)` | Real `Attributes.m_attributeModifiers` 4-bucket breakdown (`raw`, `Dp`, `Dt`, `Fp`, `Ft`, `min`, `max`, `formula_clamped`, plus every `Buff`/`BasicSkill`/`EPController` source) |
| Stage/environment global buffs | `ctl global-buffs` / `s.global_buffs()` | Active `BattleController.m_globalBuffs` + blackboards |
| Every damage, heal, EP, passive regen, shield block, cancel, buff, skill event | `ctl trace` / `s.trace_read()` | Unified `ApplyModifier` (`damage`, `heal`, `ep_damage`, `ep_heal`, `sp_change`, `skipped`, `cancelled` with `cancel_reason` + `extra_data` + `ignore_for_sp` + `source_owner`), `hp_recovery`, `ep_break`, `buff_start/end`, `skill_start/end` |
| **What happened to each enemy (where it walked, who killed it, `HP_ZERO` vs `FALLDOWN`)?** | `ctl timeline` / `s.enemy_timeline()` | One compact record per enemy: `first_frame`, `start_pos`, `last_alive_pos`, `states` visited, `death.{frame,pos,hp,reason}`, `damage_by`, `ep_damage_by` |
| Arbitrary C# / IL2CPP probe | `ctl eval <lua>` / `s.lua_eval(code, raw_json=True)` | Runs directly on Unity main thread with `xlua.private_accessible` |

---

## 4. Headless Debugging Playbook (No Screen Needed!)

When an experiment does not behave as expected, **do NOT guess from memory**—follow this 5-step sequence:

1. **Run `timeline` first** (requires `frame-rec --on` before stepping):
   - Immediately answers: *Did the enemy ever spawn? How far did it walk (`last_alive_pos`)? Did it enter `state 9 (UNBALANCE)`? Who actually killed it (`damage_by` / `ep_damage_by`) and with what `death.reason` (`HP_ZERO`, `FALLDOWN`, `REACH_EXIT`)?*
   - Classic failure caught in 1 second: an AoE skill (like Virtuosa S3 or Ch'en Alter S3) killed a test enemy on another lane before it reached your target operator!
2. **Run `range <unit> --ascii-only`** for every operator on the map:
   - Never rely on mental math for Spreadshooter cones, Phalanx/Virtuosa S3 circles, or rotated directional ranges. Inspect the `**` / `E*` overlay directly.
3. **Inspect `trace` filtered by `kind` or `target`**:
   - Missing damage? Check `kind="cancelled"` (`BLOCKED`, `MISS`, `HIT_FAILED`, `UNHURTABLE`, `HEAL_FREE`) or `kind="skipped"` (life-loss `SKIP_MODIFIER_EVENT=128`).
   - Missing healing on a `HEAL_FREE` unit (Mudrock, Penance, Mon3tr)? Passive regen bypasses `ApplyModifier` and appears under `kind="hp_recovery"`.
   - Elemental injury appears under `kind="ep_damage"` / `kind="ep_break"`, NOT `kind="damage"`.
4. **Run `attrs <target>` and `unit <target>`**:
   - Check `formula_clamped == final` and inspect `sources[]` to see every active `Buff`, `BasicSkill`, or `EPController` modifier contributing to `Dp / Dt / Fp / Ft`.
   - Check `abnormal.flags` / `abnormal.immunes` / `abnormal.antis` and `buffs[].enabled` (silenced/overridden buffs stay in `m_buffUidMap` with `enabled=false`).
5. **Isolate & A/B verify determinism (`realtime` vs `fast`)**:
   - Reproduce with only the 1–2 relevant units first.
   - When verifying sensitive timing/physics (`DA-U04`, `DA-C01`, `DA-C07`, `DA-C13`), run the exact same `run_plan` with `frame_recorder(True)` in BOTH `mode="fast"` and `mode="realtime"` and verify **0 per-frame logical diffs** and **0 trace diffs** before trusting `fast` results.

---

## 5. Essential Lab Controls & Gotchas Summary

- **Lab shortcuts**: `set_cost(dp)`, `set_sp(unit, val_or_None)`, `set_hp(unit, val)`, `kill(unit, skip_reborn=False, mode="hp_zero"|"finish")`, `set_god_mode(unit, True)`, `add_buff(unit, key, bb)`, `remove_buff(unit, key)`, `spawn_enemy(enemy_id, route_index=0, level=0)`.
- **Remember these 6 critical engine semantics** (full details in [engine-pitfalls-and-debugging.md](./references/engine-pitfalls-and-debugging.md)):
  1. `set_hp(u, 0)` calls `Entity.SetHpDirectly(0)` -> creates a **0-HP walking zombie** (`unfinished=True, finish_reason=NONE`); use `kill(u, mode="hp_zero")` for real `OnHpZero`/death/reborn.
  2. `extra.alive` flips `false` immediately on death, whereas `extra.is_alive` stays `true` for ~30 frames (`ENEMY_DEAD_TIME = 1s`) during the fadeout animation.
  3. Penance (`斥罪`) / Mudrock (`泥岩`) / Doc (`医生`) shields use `Nodes.BlockDamage` (`shield_to_show`, `BLOCKED=3`, `extra_data`); `Entity.m_es` (`es`/`max_es`) is the engine barrier slot.
  4. `ep.values[elem].remaining` counts **down** from `max_ep` (`1000` normal/elite, `2000` Boss) to `0`; `accumulated = max_ep - remaining`.
  5. `Attributes.GetValue(MOVE_SPEED)` is raw; real movement speed is `Entity.moveSpeed = MOVE_SPEED * 0.5`.
  6. `BattleDevChannel` allows at most **1 un-drained player op (`deploy`/`skill`/`withdraw`) per tick** (`run_plan` automatically sequences multiple same-frame player ops 1 frame apart).

---

## 6. Post-Run Validation & Hygiene Checklist

Before finishing any dynamic verification task, always confirm:
1. `ark-battle ctl stop` ran (or Python exited `with BattleSession.start(...)`).
2. No leftover `ArkStudioPlayer.exe`, `wineserver`, or stray `Xvfb` processes remain (do NOT touch running `:5173` Wiki or `:5174` Blueprint servers):
   ```bash
   pgrep -af "ArkStudioPlayer|wineserver|Xvfb" || echo "CLEAN"
   free -h
   ```
3. Nothing was written under `/tmp`.

---

## 7. Keep This Skill Living

Whenever a dynamic run uncovers a new engine quirk, XLua pitfall, or faster diagnostic pattern, immediately append it to [engine-pitfalls-and-debugging.md](./references/engine-pitfalls-and-debugging.md) (or add the command shortcut here) so future sessions avoid re-diagnosing the same issue.

