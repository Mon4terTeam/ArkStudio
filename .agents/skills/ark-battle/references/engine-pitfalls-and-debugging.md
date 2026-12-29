# `ark-battle` Engine Pitfalls, Verification Semantics & Troubleshooting Reference

Read this reference when writing custom XLua probes, debugging subtle mismatches, or designing dynamic verification tests against our static decompilation Wiki (`docs/mechanics/`).

---

## 1. Frame Stepping & `fast` vs `realtime` Determinism

- **Logical tick rate**: Fixed `30 Hz` (`Time.fixedDeltaTime = 0.0333333015f`, **`BattleController.deltaPlayTimeFP = 0x08888800`** — NOT `0x08888890`!; `GlobalConsts.HALF_FIXED_DELTA_TIME_FP = 0x04444400`). Every `step(frames=...)` / `step(to_frame=...)` schedules strictly in integer `BattleController.fixedFrameCnt`.
- **Important `.skel` keyframe shift**: Because `deltaPlayTimeFP = 0.0333333015f < 1/30`, every exact `k/30` `.skel` keyframe at `timeScale = 1.0` falls strictly short on tick `k` and fires on tick **`k + 1`** (`frame = f_play + k`).
- **How `mode="fast"` works (`PumpFastStep` in `battle_dev_channel.cpp`)**:
  - Inside 25 ms CPU batches, unpauses (`isPaused=false, Time.timeScale=1.0`) and invokes the real `BattleController.FixedUpdate` trampoline directly until reaching exact `target_frame`, then re-pauses **before returning to Unity** so Unity's native `TimeManager` emits 0 stray ticks (`0` overshoot).
  - Keeps `isAdditionalFrame == false` and `SpineAnimator.EnableManualUpdate == true`, so the full 6-stage `OnTick` pipeline runs identically to `1x` (including Stage 5 `Physics2D.Simulate`, Stage 6.1 `CoroutineSimulator`, Stage 6.3–6.4 `SpineAnimator.OnTick` + `FlushPose`).
- **Known non-logical visual-only difference (`Enemy.States.FallDownState.m_tween`)**:
  - Per `dump.cs` L461147, `FallDownState` animates an **already-dead** (`alive == false`, `currentStateId == -1`, `finishReason == FALLDOWN`) corpse into a pit using a Unity render-frame `DG.Tweening.Tween` (`Time.deltaTime`).
  - Therefore, during the ~28 frames after a `FALLDOWN` kill while the corpse dissolves, its visual `mapPosition (x, y)` can differ by `~0.0005` between `fast` and `realtime`, while **every alive unit (`alive == 1`)**—including Box2D `UnbalanceState` (`state == 9`) velocities `(vx, vy)`, positions `(x, y)`, HP, ES, SP, EP, ammo, buffs, and all trace events—remains **100% bit-for-bit identical on every single logical frame**.
  - When writing per-frame determinism assertions, compare `enemies` with `x, y` masked ONLY when `alive == 0 and finish_reason == "FALLDOWN"`, and keep strict bit-for-bit equality on everything else.
- **Overhead note**: Turning on `frame_recorder(True)` executes a Lua `OnTick` snapshot every frame (~40–50 fps in `fast`). Leave `frame_recorder` OFF when fast-forwarding long stretches (1,000+ fps / ~34x), and enable it only for windows where you need per-frame trajectories or `timeline`.

---

## 2. Verified Engine Semantics (Static Wiki + Live Calibrated)

### `Entity.alive` vs `Entity.isAlive` vs `Entity.unfinished`
- On death (`FinishMe`), **`alive`** and **`unfinished`** flip to `false` immediately, `currentStateId` becomes `-1 (TERMINAL)`, and `finishReason` becomes `HP_ZERO (2)`, `FALLDOWN (3)`, `HP_ZERO_WITH_NO_SOURCE (8)`, etc.
- **`isAlive`** stays `true` for `ENEMY_DEAD_TIME = 1.0s` (30 frames) while the enemy fades out, after which it is removed from `UnitManager.enemies`.
- `lab.find_unit()` prefers `u.alive == true` first and only falls back to `u.isAlive == true` if no live match exists.

### `Entity.SetHpDirectly(0)` vs `lab.kill()`
- `lab.set_hp(u, 0)` calls `Entity.SetHpDirectly(0)`: bypasses `minusHp`, `OnBeforeTrySetHpZero`, and **`OnHpZero` / `FinishMe`**—creating a `0 HP` unit that stays `unfinished=true, state=1 (MOVE), finishReason=NONE`.
- `lab.kill(u, mode="hp_zero", skip_reborn=False)` calls `Entity.SetHpInternal(-(maxHp + maxMinusHp + 1), force=true, noSource=true, skipReborn=skip_reborn)`, triggering real `OnHpZero` / `CheckReborn` / `OnReborn` / `FinishMe`.
- `lab.kill(u, mode="finish")` calls `Entity.FinishMe(HP_ZERO_WITH_NO_SOURCE)` directly.

### Shield (`Nodes.BlockDamage`) vs Barrier (`Entity.m_es`) vs Passive Regen (`_UpdateHpRecovery`)
- **Times-block shields** (e.g., Mudrock `mudrok_t_1[shield_c]`): `has_shield = false` on the buff (no white HP bar), cancels incoming hits with `kind="cancelled"`, `cancel_reason="BLOCKED"`, `extra_data = blocked_dmg`.
- **Numerical shields** (e.g., Penance `judge_t_1`, Doc `rdoc_t2[shield]`, Humus `humus_t_1`): `has_shield = true`, shown in `unit.shield_to_show` (`Entity.ShieldUIController`), also implemented via `Nodes.BlockDamage` (`BLOCKED` if fully absorbed, or spillover `value = rem` + `extra_data = blocked`). Note that Doc/Humus/Varkis only use `Entity.m_es` as a 0-frame transit bucket (`HEAL_CAN_GENERAL_SHIELD=1024` -> `ON_ES_OVER_ZERO` -> drain into `BlockDamage` blackboard `dynamic`).
- **Engine barrier `Entity.m_es`**: Read via `unit.es` / `unit.max_es` (`maxHp * Max(m_maxEsRatio, FP.Min)`). Absorbs damage inside `DoApplyModifier` BEFORE HP drops, with `real_delta = (newHp - oldHp) + (newEs - oldEs)`.
- **Passive HP regen** (e.g., Perfumer global talent, Angelina): Driven by `Entity._UpdateHpRecovery`, **bypasses `ApplyModifier`** (heals even `HEAL_FREE` units like Mudrock/Penance/Mon3tr), and is recorded under `kind="hp_recovery"`.

### 4-Bucket Attributes (`Attributes.m_attributeModifiers`)
- Real formula (`attrs` command):
  $$\text{final} = \text{Clamp}\Big(\big((\text{raw} + D_p) \times \max(0, D_t) + F_p\big) \times F_t,\ \min,\ \max\Big)$$
- `Attributes.m_attributeModifiers[idx]` includes ALL `IAttributesModifier` sources (`Buff`, `BasicSkill`, `EnemySkill`, `EPController`, etc.), not just `BuffContainer`.
- `Buff.m_attributeFinalScalers[idx]` already has `SharedUtils.ProcessFinalScaler` applied—never apply it a second time.
- `Entity.moveSpeed == Attributes.GetValue(MOVE_SPEED) * 0.5` (`BattleOptions.MOVE_MULTIPLIER = 0.5`).
- `Entity.attackTime == base_attack_time / (Clamp(attack_speed, 10, 600) / 100)`.

### Elemental Injury (`TargetType.EP`, `m_epArray`, `EPController`)
- `Entity.m_epArray[1..5]` (`SANITY=1, WATER=2, FIRE=3, DARK=4, ANGER=5`) is a **countdown** from `max_ep` to `0`.
  - Normal/Elite enemies & operators: `max_ep = 1000` (+ attribute modifiers).
  - Boss (`EnemyLevelType.BOSS = 2`): `max_ep = 2000` (`1000 + EXTRA_MAX_EP_BY_LEVEL_TYPE[2]`).
- `unit_detail` reports both `remaining` (raw `m_epArray[i]`) and `accumulated` (`max_ep - remaining`).
- When `remaining <= 0`, `EPController.OnElementBreak` fires (`kind="ep_break"`), sets `is_in_break_recovery = true`, and blocks further conventional EP changes until recovery completes.

---

## 3. Custom XLua Probe Pitfalls (`lua_eval` / `pre_lua`)

1. **XLua `tostring(enum)` appends `: <int>`** (e.g., `"HP: 0"`, `"FALLDOWN: 3"`, `"MELEE: 1"`). Always use `__ark_lab.enum_name(val)` instead of raw `tostring(val)` when comparing enum names!
2. **64-bit bitmasks (`attributeMask`, `abnormalFlagMask`, etc.)**: Avoid Lua 5.3-only `&` / `>>` operators if portability matters; use `__ark_lab.to_int(mask)` and `math.floor(mask / (2 ^ bit)) % 2 == 1` (exact up to 52 bits, covering all 46 `AbnormalFlag` bits).
3. **`pre_battle_lua` size cap is 4096 bytes**: Only use `pre_lua` for tiny pre-start hooks (like early AVG skip or RNG/loading hooks); load large inspection/hook scripts over TCP `s.lua_eval(...)` (256 KiB request limit, 1 MiB response limit).
4. **C# value types (`struct`) cannot be passed as `nil`**: e.g., `BattleController.CreateEnemy` requires `CS.Torappu.Battle.Scheduler.SchedulerSnapshot()`, NOT `nil`.
5. **Life point & cost getters**: On `BattleController`, use `bc:GetCost(CS.Torappu.PlayerSide.DEFAULT)` and `bc:GetLifePoint(CS.Torappu.PlayerSide.DEFAULT)` (there is NO `bc.lifePoint` property).
6. **`hotfix_ex` with `ref` struct parameters**:
   - `void OnAppliedModifier(ref Modifier m)` -> Lua returns `mod`.
   - `bool ApplyModifier(ref Modifier m, bool force)` -> Lua receives `(self, m, force)`, calls `local applied, out_mod = self:ApplyModifier(m, force)`, and MUST `return applied, (out_mod or m)`.
7. **`BuffContainer` enumeration**: Always iterate `container.m_buffUidMap` filtering `!b.isFinished`, NOT `m_buffs.m_internalList` (which can retain stale finished buffs at index `0` due to the official `ClearWithWhiteList` Pass 3 `i > 0` bug).
8. **Reading live attack/skill ranges (`SelectorTrigger` vs `TargetSelector`)**: Base attack `u.rangeToShow` is a `SelectorTrigger` wrapper whose inner `TargetSelector` lives at `range_obj.selector` (call `sel:FindTiles(u.mapPosition)`). Aura skills (e.g., Virtuosa S3) keep `u.isInSkillState == false` while `u.skill.isAffecting == true` and put the skill's expanded range in `u.skill.rangeToShow`. `__ark_lab.unit_range()` already handles both automatically.
9. **Never `hotfix_ex` `SpineAnimator.ApplySpinePose` when `SpineAnimatorBatchUpdater` is enabled (`s_enabled == true`)**: `_ApplyPendingPose` invokes `ApplySpinePose` inside `Parallel.For` on worker threads (causing XLua race/misses). Always hook **`SpineAnimator.DrainSpineEventQueue`** (always sequential on Unity main thread, right before `EventQueue.Drain()` clears `q.eventQueueEntries`).
10. **Spine C# delegates (`AnimationState.Complete` / `Event`) are NOT in `CSharpCallLua`**: Passing a Lua function throws `InvalidCastException`. Read `skel.state.queue.eventQueueEntries` (`Complete=4`, `Event=5`) inside `SpineAnimator.DrainSpineEventQueue` instead.
11. **Exact C# namespaces & static properties**:
    - `CS.Torappu.Config.RemoteConfig.instance` (NOT `CS.Torappu.RemoteConfig`).
    - `CS.Torappu.Battle.DamageType`, `CS.Torappu.SourceApplyWay`, `CS.Torappu.MathUtil`, `CS.Torappu.Battle.BattleOptions.MOVE_MULTIPLIER` (static `ObscuredFloat`).
    - `BattleController.deltaPlayTimeFP`, `BattleController.fixedFrameCnt`, and `BattleController.randomImp` are **static** properties on `CS.Torappu.Battle.BattleController`, not instance fields.
    - `Tile` coordinates are `tile.row`, `tile.col`, `tile.gridPosition` (NOT `tile.position`, which returns `nil`).
12. **XLua C# collection & `FP` API quirks**:
    - `Deck.m_cards`, `Deck.cards`, and `OperaCommand.operaNodes.Value` are C# arrays (`.Length`, NOT `.Count`).
    - `UnitManager.allUnits` / `.characters` / `.enemies` are `UnorderedArray<T>` (lowercase `.count`, NOT `.Count`).
    - `ListDict<K, V>` indexer `dict[i]` binds `get_Item(K key)` instead of index lookup — iterate via `dict:GetEnumerator()`.
    - `FP` arithmetic uses `CS.Torappu.FP.FastAdd` / `FastMul` (not `op_Addition`/`op_Multiply`).
    - Nested private state classes (`Enemy.States.UnbalanceState`, `FallDownState`): reflect via `typeof(CS.Torappu.Battle.Enemy):GetNestedType("States", BindingFlags.Public):GetNestedType("UnbalanceState", BindingFlags.NonPublic)` (cannot `+` two `BindingFlags` enums in XLua), and read owning enemy via `self.data` after `xlua.private_accessible(t.BaseType.BaseType)`.
    - Nested `IHotfixable` classes like `GameModeFactory.DefaultGameMode` fail `util.hotfix_ex(...)` (`can not find c# type`); hook top-level classes instead.
13. **IL2CPP stripped Unity physics / PlayableDirector getters**: `PhysicsMaterial2D` strips `get_bounciness`/`get_friction`, `Rigidbody2D` strips `get_drag`, `Collision2D` strips `GetContact(i)` (`m_ContactCount`/`m_ReusedContacts` are internal; `relativeVelocity` is public), and `PlayableDirector` strips `get_timeUpdateMode`.
14. **Lua boolean ternary trap & `raw_json`**: In Lua, `x and false or nil` evaluates to `nil` (dropped by `json_encode`); assign booleans with `if x ~= nil then out.k = x.prop and true or false end`. When calling `s.lua_eval(code, raw_json=True)`, always return `__ark_lab.json_encode(...)`.
15. **Ammo counter reset & `CreateCardBuff` double-add**:
    - `AbilityEventCounter` computes `remainingCount = m_maxCount - m_eventCount`; reset ammo cleanly via `sk.m_progressSource.m_eventCount = 0`.
    - `Deck.Card.CreateCardBuff(...)` already calls `AddCardBuff` internally; never call both `CreateCardBuff` and `AddCardBuff`.
    - `CardBuff.m_modifiers` is indexed by `(int)ModifierType` (`0..5`), so combining two modifiers of the same type requires two separate `CardBuff` instances.
    - `DeckBuffWrapper.GetValue` reads strictly from `Blackboard` (`loadFromBlackboard == true`).
16. **Filter normal-attack lookalikes in traces**: Some talent projectiles (e.g., Exusiai Alter Talent 1 `projectile_chr_angel2_t1`) also emit `attack_type == NORMAL`; filter by `Projectile.key` or `AbilityStandard.name` when counting primary attack hits. And `ALLY`-side special enemies (e.g., `enemy_1236_bouncy_3`) live in `unitManager.allUnits`, not `unitManager.enemies`.

---

## 4. Common Failure Signatures & Instant Fixes

| Symptom | Likely Root Cause | Fix |
|---|---|---|
| `[pending_operation_exists]` | Tried to enqueue 2 player ops (`deploy`/`skill`/`withdraw`) without stepping 1 frame between them | Use `commit=True` (default), or use `run_plan()` which automatically sequences multi-op frames |
| `[tile_not_buildable]` | Wrong height/terrain or tile occupied | Run `ctl tiles <card>` first to see exact legal `(row, col)` coordinates |
| `[skill_not_ready]` | Skill is already active (`in_skill=true`), SP insufficient, or auto-trigger/passive skill | Check `ctl unit <op>` -> `skill.op_triggerable`, `skill.is_affecting`, `skill.sp` |
| `[insufficient_cost]` | Ran out of DP during setup | Call `set_cost(99)` between deploy batches or pass `--initial-cost 99` |
| Expected combat/falldown didn't happen | Another operator's range cleared the lane early, or enemy walked slower than expected | Run `ctl timeline` + `ctl range <op> --ascii-only` |
| `spawn_enemy` fails with `EnemyDB.TryGet failed` | Enemy ID isn't preloaded in the stage's `enemyDbRefs` | Pass `--extra-enemies enemy_xxx` (or `extra_enemies=[...]` in `BattleSession.start`) |
