# ArkBattle Pure-C++ Native Combat Foundation (`ark::engine`) — Architecture & Module Design

> **Design Mandate**: Replace all XLua `hotfix_ex` runtime hooks for custom operators, custom multi-phase bosses, and battle tracing with a single, clean, reentrancy-safe, zero-RVA-hardcoding **C++20 + MinHook + IL2CPP Reflection** foundation inside `ark-battle/native/`.
>
> **Core Invariants**:
> 1. **Zero `xlua.hotfix` in the custom combat / trace hot path** — all method interception flows through one authoritative `BattleHookBus` (MinHook trampolines).
> 2. **Zero hardcoded RVAs or unverified offsets** — every hooked method is resolved by exact declaring type + parameter signature via `ARK_HOOK`; every mirrored C# value type (`FP`, `ObjectPtr`, `Modifier`, `AttackInfo`, `ContextSnapshot`) is verified at startup via `ARK_VALUE`.
> 3. **Reentrancy-safe & multi-listener** — nested `ApplyModifier` / `SetHpInternal` calls always traverse the full hook chain; tracer, god-mode, custom operators, and custom bosses compose cleanly without overwriting each other.
> 4. **Zero-copy in-place `ref struct` mutation** — `Modifier*` and `AttackInfo*` are mutated directly via native pointers (eliminating XLua `ObjectTranslator` slot corruption).
> 5. **Strict `/W4 /WX` parity** across Linux cross-compile (`build_linux.py` / `clang-cl`) and Windows native (`build.ps1` / `MSVC`).

---

## 1. Module Dependency Graph (Strictly Acyclic, Flat in `ark-battle/native/`)

```
toolchain/nlohmann/json.hpp            (Vendored standard nlohmann::json — zero hand-rolled parser)
toolchain/quickjs-ng/                  (Vendored QuickJS-NG v0.10.1 C11 sandboxed ES2023 VM)
       │
       ├──► custom_manifest.{h,cpp}    (Typed C++20 AST for `ark-custom-manifest-v2` JSON)
       │
battle_types.h + native_bindings.inl   (Verified Win64 ABI structs + enum values + ARK_HOOK / ARK_METHOD)
       │
       ├──► battle_hooks.{h,cpp}       (Single MinHook trampoline registry & priority listener bus,
       │         │                      incl. zero-[Hotfix] Attributes/BlockManager, CreateSkill,
       │         │                      AbilityStandard.OnSpellStart, Projectile & Route hooks)
       │         │
       │         ├──► battle_tracer.{h,cpp}        (Native C++ ring-buffer event tracer, per-frame
       │         │                                  recorder, and native god-mode guard)
       │         │
       │         ├──► custom_ep_system.{h,cpp}     (Extensible #6+ custom elemental injury side-table
       │         │                                  & vanilla EP compatibility layer, Gaps 1-4)
       │         │
       │         ├──► custom_stage_system.{h,cpp}  (Declarative & event-driven zones, links, 30Hz
       │         │                                  deterministic timer queue, meters, tag guards)
       │         │
       │         ├──► script_engine.{h,cpp}        (Embedded QuickJS-NG VM + ark_script_api.inl +
       │         │                                  O(1) watch filters + dangling-safe proxies +
       │         │                                  30Hz hot-path trajectory/pursuit controllers)
       │         │
       │         └──► custom_injector.{h,cpp}      (Pure IL2CPP reflection injector: RangeDB, 39-field
       │                   │                        BuffDB/BuffTemplate, pure zero-chassis Character/
       │                   │                        Token/Trap with UnitMode[0..1], pure native Unity
       │                   │                        BasicSkill/Ability/Behaviour assembly, static
       │                   │                        AbilityEventCounter on Mode[1], EnemyDB,
       │                   │                        preload & external_assets)
       │                   │
       │                   └──► custom_runtime.{h,cpp}  (Thin generic battle-lifecycle coordinator &
       │                                                 `custom_snapshot` telemetry / load report)
       │
       └──► Integration Points (minimal surgical edits):
              • bootstrap.cpp          (install BattleHookBus hooks & subsystems on OnIl2CppInit)
              • configuration.{h,cpp}  (parse `sandbox.custom_manifest` / `custom_manifest_path`)
              • battle.cpp             (invoke CustomRuntime + ScriptEngine + EP/Stage Prepare/Reset)
              • battle_dev_channel.cpp (native JSON commands: `custom_snapshot` incl. `script`,
                                        `ep_system`, `stage` telemetry, `trace_*`, `frame_log_*`, `god_mode`)
              • sources.json + build_linux.py & build.ps1 (shared C++20 + QuickJS-NG build manifest,
                                        `gen_ark_dts.py` auto-sync, `/STACK:8388608`)
```

---

## 2. Module Responsibilities & Contracts

### Module 1: Vendored `nlohmann/json` & `quickjs-ng v0.10.1`
- **`toolchain/nlohmann/json.hpp`**: Standard header-only JSON parser/serializer used across `custom_manifest.cpp`, `battle_tracer.cpp`, `custom_ep_system.cpp`, `custom_stage_system.cpp`, `custom_runtime.cpp`, and `script_engine.cpp`.
- **`toolchain/quickjs-ng/`**: 5 pure sandboxed C11 core sources (`cutils.c`, `libregexp.c`, `libunicode.c`, `quickjs.c`, `xsum.c` — no `quickjs-libc.c`, no wall-clock/OS I/O, 100% deterministic). Linked with `/STACK:8388608` (8 MiB Win64 stack) in both `build_linux.py` and `build.ps1`.

### Module 1b: `script_engine.{h,cpp}` + `ark_script_api.inl` + `ark-engine.d.ts` — Zero-Recompile Dynamic Mechanics Layer
- **Fresh Isolated VM per Battle**: Creates a deterministic `JSRuntime` (64 MiB memory limit, 4 MiB JS stack) + `JSContext` on `PrepareForBattle`, cleanly destroyed on `Reset()`.
- **O(1) Hot-Path C++ Filtering**: `ark.watchAttributes(uid)` and `ark.watchBlock(uid)` register entity pointers/UIDs in native `std::unordered_map`/`std::unordered_set` so `Attributes.GetValue` and `BlockManager.GetBlockRadius` / `Enemy._CheckMotionModeBlockable` only enter QuickJS-NG for watched entities.
- **Zero-Copy Dangling-Safe Proxies**: `ArkModifierProxy` (`Modifier*`) and `ArkAttackInfoProxy` (`AttackInfo*`) allow direct in-place mutation inside `beforeApplyModifier` / `calculateDamage` / `actionNode` and automatically clear opaque pointers on callback exit (`ScopedOpaqueGuard`).
- **Real Engine Entity Spawners & Transparent Engine Primitives**:
  - `ark.spawnToken(key, host, row, col, dir, opts?)` — spawns real `Torappu.Battle.Token` / `Torappu.Battle.Trap` via `Deck.FindCardById -> Deck.SpawnCharacterOrToken` + `BattleController.CreateRuntimeInstance` + `BattleController.CreateNpc` fallback, with explicit opt-in controls (`checkBuildable`, `consumeCard`, `consumeDeployCnt`, `force`, `ignoreHostAlive`, `sideType`, `skillIndex`, `allowFallbackCreate`).
  - `ark.spawnStaticProjectile(key, src, row, col, { lifeTime, blackboard })` — resolves a live `Ability` (`Entity.m_abilities` → `get_traitAbility` → `m_cachedAbilities`) and invokes `BattleController.CreateProjectile` (`blackboard` supports `number | string | boolean`), coupled with `ark.setProjectileLifeTime` / `ark.stopProjectile` and `projectileBorn` / `projectileHit` / `projectileStop` hooks.
  - `ark.addBuff(target, key, source?, bb?)` supports `number | string | boolean` blackboard pairs; `ark.removeBuff(uid, key, decStack?, decCnt?)` supports stack-decrementing removal; `ark.setHp(uid, hp, opts?)` exposes explicit `{ direct, force, noSource, skipReborn }`.
  - **Pure QuickJS-NG Deployment & Overlay Hook** (`ark.on("checkBuildable", (ev) => ...)` + `ark.getTileSlotCount` / `ark.getTileUnits(row, col, opts?)`): Thin policy-free forwarding on `Tile.CheckBuildable`, `Deck.Card.CheckBuildable`, `Tile.VerifyOverlap`, and `Tile.LocateCharacter` (zero overhead when unregistered; zero hardcoded C++ rules or private manifest flags). `ark.getTileUnits(row, col, { includeChars, includeEnemies, sideMask })` transparently returns BOTH characters and enemies on the tile by default.
  - **Atomic Movable Unit Spawner (`ark.spawnEnemy` + independent `Enemy` flags)**: `ark.spawnEnemy(enemyKey, waypoints, { side, blockSide, canNotExit, countInTotal, harmful, logInStats, visitEveryCheckPoint, reachDistance, motionMode, level, buffs })` spawns a real `Torappu.Battle.Enemy` along `Map.GenerateRuntimeRoute` with zero hidden policy bundling. Manifest `enemies[]` likewise exposes independent `side_type_index`, `specific_block_mask`, `can_not_exit`, `not_count_in_total`, `mark_unharmful`, `dont_log_in_stats` and defaults all 5 `EnemyStatsSpec` immunities to `false`.
  - **Deck & Cost Meta-Rules (`BattleCostManager` + `DeckRawCostOverrideManager` + `SortDeckRuntime`)**: Native bindings for negative DP floor (`setMinCost`/`setMaxCost`/`modifyCost`), DP regen speed modifiers (`addCostTimerModifier`/`removeCostTimerModifier`/`getCostTimerPeriod`), single-slot raw cost overrides (`overrideRawCosts`/`clearRawCostOverride`), runtime hand sorting (`sortDeck`/`moveCardToIndex`/`listDeckCards`), card hiding (`hideCard`/`setCardHidden` with optional `force`), and token stack/deploy-limit expansion (`forceRechargeCard`). Host token recharge on deploy uses explicit `initial_cnt` or native `Nodes.RechargeTokenByKey` in host talents/skills.
  - **Pure-C++ Parametric Projectile Trajectories (`Projectile.OnTick` hook, ZERO per-frame JS overhead)**: `ark.setProjectileTrajectory(proj, spec)` drives `orbit`, `rebound` (with `bounceOnHighland`, `bounceOnBounds`, `bounceOnUnpassable`, `stopOnMaxBounces`, `speedScalePerBounce`), and `boomerang` trajectories 100% in C++ at 30Hz via `VisualObject.SetPosition`. Proximity damage is explicitly opt-in (`dealDamage` defaults `false`, firing `projectileCustomHit(proj, target, 0)`); when `dealDamage: true`, applies deterministic UID-sorted `BattleFormula.CalculateDamage` + `ApplyModifier` respecting explicit `targetSide`, `motionMask`, `respectTargetFree`, `respectInvincible`, `applyWay`, and `attackType`.
  - **Pure-C++ Autonomous Pursuit / Steering (`Enemy._MoveByRoute` hook, ZERO per-frame JS overhead)**: `ark.setUnitPursuit(entity, spec)` / `clearUnitPursuit` steers BOTH hostile enemies AND ally movable units directly in C++ (`target_uid`, `lowest_hp_ally`, `lowest_hp_ratio_ally`, `highest_atk_ally`, `nearest_enemy`, `nearest_ally`, `point`, with explicit `onTargetLost: "hold" | "route"`, `respectPassable`, `respectTargetFree`, `respectTaunt`, and `stopDist`) while calling `VisualObject.SetPosition` + `Enemy.UpdateCurrentTile` + `FaceToCalculateDirection` so native combat/blocking engages seamlessly.
  - **Dynamic Tile Rewriting & SPFA Route Recalculation (`Tile.RewriteOptions` + `Tile.RestoreOptions` + `Map.UpdatePassableMap` + `Map.UpdateRoutes`)**: `ark.getTileInfo`, `ark.rewriteTile`, `ark.restoreTile`, `ark.updateMapRoutes`, and `ark.getMapSize` backed by startup-verified `TileOptions` (`ARK_VALUE`, 24B/4B align).
- **Strict TypeScript Pre-Flight**: `ark-battle/native/ark-engine.d.ts` enables `tsc --noEmit --strict --allowJs --checkJs --target ES2022` static validation before booting Wine.

### Module 2: `battle_types.h` + `native_bindings.inl` — Startup-Verified IL2CPP ABI Mirrors
Every struct below is checked against live IL2CPP metadata during `ResolveNativeBindings()` via `ARK_VALUE` (mismatch throws immediately at startup rather than corrupting memory):

| C++ Struct | IL2CPP Type | Size / Align | Key Verified Fields |
|---|---|---:|---|
| `FP` | `Torappu.FP` | `8 / 8` | `int64_t raw` (`Q32.32`, `kOne = 1LL << 32`, `FromDouble`, `AsDouble`, `AsFloat`) |
| `ObjectPtr` | `Torappu.Battle.ObjectPtr<Entity>` | `16 / 8` | `Object* obj` (`+0x00`), `uint32_t cached_uid` (`+0x08`) |
| `AttackInfo` | `Torappu.Battle.BattleFormula+AttackInfo` | `40 / 8` | `int32_t damage_type` (`+0x00`), `FP origin_atk` (`+0x08`), `FP atk` (`+0x10`), `FP atk_scale` (`+0x18`), `FP atk_addition` (`+0x20`) |
| `Modifier` | `Torappu.Battle.Modifier` | `152 / 8` | `m_source` (`+0x00`), `m_target` (`+0x10`), `m_original_source` (`+0x20`), `m_value` (`+0x30`), `ignore_for_sp` (`+0x38`), `shared_flag_mask` (`+0x3C`), `real_delta` (`+0x48`), `extra_data` (`+0x50`), `target_type` (`+0x60`), `delta_type` (`+0x64`), `damage_type` (`+0x68`), `apply_way` (`+0x6C`), `cancel_reason` (`+0x70`), `attack_type` (`+0x74`), `element_type` (`+0x78`), `origin_atk` (`+0x80`), `origin_value` (`+0x88`), `player_side` (`+0x90`) |
| `ContextSnapshot` | `Torappu.Battle.Action.Context+Snapshot` | `256 / 8` | `source` (`+0x00`), `target` (`+0x08`), `buff` (`+0x10`), `ability` (`+0x18`), `modifier` (`+0x20`), `main_target` (`+0xC8`), `atk_info` (`+0xD0`), `main_buff` (`+0xF8`) |
| `TileOptions` | `Torappu.Battle.Tile+Options` | `24 / 4` | `buildableType` (`+0x00`), `passableMask` (`+0x04`), `overrideObstacleLikeMoveCost` (`+0x08`), `advancedBuildMask` (`+0x0C`), `heightType` (`+0x10`), `forceSetHeightType` (`+0x14`) |

Also provides strongly typed `enum class` mirrors (`DamageType`, `ElementType`, `SourceApplyWay`, `ModifierTargetType`, `ModifierDeltaType`, `CancelReason`, `SourceAttackType`, `MotionMode`, `FinishReason`, `CardState`) matching `2.8.01` `dump.cs` verbatim.

### Module 3: `battle_hooks.{h,cpp}` — Single Authoritative MinHook Bus
- **Hooks Registered in `native_bindings.inl` & Queued in `bootstrap.cpp`**:
  1. `Entity_ApplyModifier`: `bool (Object* self, Modifier* mod, bool force, const Method*)`
     - Tracks `reentrancy_depth` (unsigned int) so nested synchronous calls (`ON_AFTER_OUTPUT_DAMAGE` → `ApplyModifier`) pass through **every listener cleanly** with exact nesting depth!
     - Dispatches `OnBeforeApplyModifier` → calls original trampoline → dispatches `OnAfterApplyModifier`.
  2. `Entity_OnCalculateDamage`: `void (Object* self, Object* target, AttackInfo* info, const Method*)`
     - Calls original trampoline first (so official buffs & `Nodes.AtkScaleUp` run), then dispatches `OnAfterCalculateDamage(self, target, info)` allowing direct in-place `info->damage_type` / `info->atk_scale` mutation.
  3. `Entity_SetHpInternal`: `bool (Object* self, FP value, bool force, bool no_source, bool skip_reborn, const Method*)`
     - Dispatches `OnBeforeSetHp(self, FP& value, force, no_source, skip_reborn)` so multi-phase boss rebirth & god-mode intercept cleanly before HP hits 0.
  4. `Entity_GetMaxEs`: `FP (Object* self, const Method*)`
     - Dispatches `OnQueryMaxEs(self, std::optional<FP>& out)` so custom bosses get native `Entity.m_es` barrier capacity.
  5. `Entity_UpdateHpRecovery`: `void (Object* self, FP delta_time, const Method*)` (for native tracer `hp_recovery`).
  6. `EPController_OnElementBreak`: `void (Object* self, int32_t cur_ep_type, const Method*)` (for native tracer `ep_break`).
  7. `Character_OnBorn` & `Enemy_OnBorn`: `void (Object* self, const Method*)`.
  8. `BasicSkill_OnSkillStart` & `BasicSkill_OnSkillEnd`: `void (Object* self, const Method*)`.
  9. `Buff_OnStart` & `Buff_OnFinish`: native buff lifecycle events for tracer.
  10. `BattleController_OnTick`: `void (Object* self, const Method*)` (deterministic 30Hz tick after native logic).
  11. `BattleFactory_CreateEnemy` & `BattleFactory_CreateSkin`: transparent chassis routing for custom units & custom enemies.
  12. `BuffDB_TryGetTemplate`: `bool (Object* self, Object* template_key, Object** out_template, const Method*)` — returns custom rooted `BuffTemplate*` directly, immune to `LoadBuffTemplatesIfNot()`.
  13. `EnemyDB_TryGetById` (`(string, int, out LevelData.EnemyData)`) & `EnemyDB_TryGetByRef` (`(EnemyDataDbReference, out LevelData.EnemyData)`) — cleanly serves custom `LevelData.EnemyData` with zero `Undefinable<T>` generic hacks, working natively with `LevelData.waves` AND `BattleController.CreateEnemy`!
  14. `LuaNode_Execute`: `bool (Object* self, Object* bb, int32_t source_type, ContextSnapshot* snapshot, const Method*)` — native C++ hook point for embedding custom actions directly inside official `ActionNodeArray` blueprints!
  15. `Tile_CheckBuildable`, `DeckCard_CheckBuildable`, `Tile_VerifyOverlap`, `Tile_LocateCharacter`: declarative & scripted multi-unit tile overlay hooks enabling PvZ-style summon stacking directly onto occupied operator tiles (`Tile.m_buildSlots`, `slots == 2 → 1`).
  16. `TokenCard_OnFetchDataFromPrefab`: post-hooks `Deck.TokenCard.OnFetchDataFromPrefab` to apply explicit manifest fields (`m_originOccupiedRemainingCharacterCnt`, `m_dontOccupyDeployCnt`, `BuildCondition.{buildableType,_excludeOccupiedByWalkEnemy,needSpecifyDirection,limitByHostAttackRange}`, `m_cardPolicy`, `m_rechargeOnlyOnce`, `m_isInfinity`, `maxDeployCnt`, `maxDeckStackCnt`, `m_remainingCnt`), paired with `Token.SwitchCategory(EntityCategory)` on `OnCharacterBorn` and bidirectional `tokenOrHostKey`/`tokenOrHostUniqueId` host-card binding (`m_hostIsAlive` lock/unlock; host recharge uses explicit `initial_cnt` or native `Nodes.RechargeTokenByKey`, and host-death cleanup uses native `Nodes.KillTokens` / `Nodes.WithdrawTokens`).
  17. `Projectile_OnTick` & `Enemy_MoveByRoute`: O(1) `std::unordered_map`-filtered pure-C++ 30Hz hot-path hooks driving custom parametric projectile trajectories (`orbit`/`rebound`/`boomerang`) and autonomous unit pursuit/steering (`Enemy._MoveByRoute`) on both hostile enemies and ally movers with ZERO per-frame QuickJS boundary overhead.

- **Listener Registration**:
  - Typed listener interface `IBattleHookListener` with default no-op virtual methods and integer priority (`kPriorityRuntime = 100`, `kPriorityGodMode = 200`, `kPriorityTracer = 300`).
  - Zero XLua involvement; zero `__Hotfix0_*` mutation.

### Module 4: `battle_tracer.{h,cpp}` — Native C++ Event Tracer, Frame Recorder & God Mode
- Implements `IBattleHookListener`:
  - **Event Tracer**: Captures `damage`, `heal`, `ep_damage`, `ep_heal`, `sp_change`, `cancelled`, `skipped`, `hp_recovery`, `ep_break`, `buff_start`, `buff_end`, `skill_start`, `skill_end` into a pre-allocated C++ ring buffer (default 16,384 events). Records **`depth`** (reentrancy depth!) so callers can explicitly verify nested `ON_AFTER_OUTPUT_DAMAGE` triggers that XLua used to drop!
  - **Per-Frame State Recorder**: Records sorted per-frame `BattleController.OnTick` snapshots (`f`, `t`, `dp`, `lp`, `chars[]`, `enemies[]`) directly in C++ for deterministic `fast` vs `realtime` 0-diff testing.
  - **Native God Mode**: Maintains `std::unordered_set<uint32_t> god_uids`; clamps `SetHpInternal` ≥ `1.0` and tops up HP after negative HP `ApplyModifier` cleanly without touching Lua.

### Module 5: `custom_manifest.{h,cpp}` — Unified `ark-custom-manifest-v2` AST & Parser
Canonical schema parsed directly via `nlohmann::json`, aligned 1:1 with official 2.8.01 C# field names:
```json
{
  "schema": "ark-custom-manifest-v2",
  "preload": { "effects": [], "projectiles": [], "enemies": [], "skins": [] },
  "external_assets": {},
  "ranges": [
    { "id": "custom_r1", "grids": [[0, 0], [0, 1]] }
  ],
  "custom_elements": [],
  "buffs": [
    {
      "buff_key": "my_buff",
      "life_time_type": 1,      // pre-resolved enum ints from Python compiler!
      "life_time": 3.0,
      "override_type": 1,
      "max_stack_cnt": 4,
      "trigger_interval": -1.0,
      "wait_first_trigger_interval": false,
      "attr_modifiers": [{ "attribute_type": 1, "formula_item": 1, "value": 0.05 }],
      "abnormal_flags": [16],
      "abnormal_immunes": [],
      "blackboard": [{ "key": "prob", "value": 0.2, "value_str": null }],
      "events": {
        "14": [                 // Buff.Event int
          {
            "node_type": "DamageScale",
            "fields": [
              { "name": "_customKey", "kind": "string", "s": "damage_scale" },
              { "name": "_damageMask", "kind": "int", "i": 3 }
            ]
          }
        ]
      }
    }
  ],
  "operators": [ ... ],         // sub_profession_id, 7 vanilla Character fields, base_range_id, base_attack (limit_target_num/combat_attack/...), skills[] (9 vanilla BasicSkill flags, skill_level, independent range_id & attack_override), selected_skill_slot
  "tokens": [ ... ],            // explicit root_class/profession/position/entity_category/occupy_deploy_cnt/initial_cnt/max_deploy_cnt/max_deck_stack_cnt, token_or_host_key, recharge_only_once, on_born_buff_keys
  "traps": [ ... ],
  "enemies": [ ... ],           // side_type_index, specific_block_mask, can_not_exit, not_count_in_total, mark_unharmful, dont_log_in_stats, default-false immunities, on_born_buff_keys
  "stage_mechanics": { ... },
  "scripts": [ ... ]
}
```
Notice how clean pre-resolved enum ints + typed recursive `ActionNode` field descriptors (`bool` / `int` / `float` / `string` / `fp` / `buff_data` / `target_options` / `action_node` / `action_node_array`) make the C++ injector: **zero string-enum tables in C++**, **100% coverage of all 1,691 official `ActionNode` subclasses** via generic reflection!

### Module 6: `custom_injector.{h,cpp}` — Pure IL2CPP Reflection Injector & Native Unity Skill/Mode Assembler
- Holds RAII `RootHandle`s for all synthesized managed objects (`BuffData`, `BuffTemplate`, `RangeData`, `LevelData.EnemyData`, synthesized Unity prototypes), automatically unrooted on battle reset/shutdown.
- **Range injection**: Instantiates `Torappu.RangeData`, populates `List<GridPosition>`, invokes `RangeData.OnInit()` to build native `boundingBoxes`, inserts into `RangeDB.m_dataMap`.
- **Full 39-field Buff + Recursive Template injection**: Instantiates all 39 fields of `Torappu.BuffData`, `AttributeModifierData`, `Blackboard.DataPair` list, and `Torappu.Battle.BuffTemplate` with `EventToActionMap` populated by generically instantiating any `Torappu.Battle.Action.Nodes.<node_type>` (recursively handling `ActionNode` / `ActionNode[]` fields for `IfElse`, `IfConditions`, `ForEachTargetInRange`, `RandomAction`) via `il2cpp::Runtime::FindClass` + `SetField`! Registers into `BuffDB.m_dataMap` AND serves `BuffTemplate` via `BuffDB_TryGetTemplate` MinHook.
- **Pure Zero-Chassis Operator/Token/Trap Synthesis & Pure Append**: Synthesizes clean `Character` / `Token` / `Trap` prototypes on fresh `UnityEngine.GameObject`s with native `UnitMode[0]` (and `UnitMode[1]` whenever a skill overrides range/attack or uses ammo), real attack abilities (`MeleeAttack`, `RangedAttack`, `Heal`, `RangedHeal`, `EmptyAbility`), visual skin (`skin_id` or self-contained raw Spine 3.8 `external_spine` loaded from disk relative to `custom_manifest_dir` into native `SingleSpineAnimator` + `FaceSwitcher` + `SkeletonAnimation` with `Torappu/Spine/Skeleton-AlphaSplit (Z-Distorted)`), and **pure-appends** custom operators onto `BattlePlayerData.characters[]` (vanilla & custom operators coexist cleanly; empty `skills[]` natively sets `mainSkill = nullptr`).
- **Pure Native Unity Skill Assembly (`BattleController.CreateSkill`)**:
  - Assembles clean `CastSkill`, `CastSkillWithLimitTimes`, `CastSkillWithSuspendable`, `ToggleSkill`, `ReplacementSkillFixed`, and `PassiveSkill` with real official Abilities (`ActiveBuffAbility`, `ActiveAbilityWrapper`, `PassiveBuffAbility`, `CharacterNonPhysicsAuraAbility`, `ConstBoxRange` + `AuraAbilityRealCheck`, `GlobalAuraAbility` + `InAttackRangeTargetValidator`, `MeleeAttack`/`MultiMeleeAttack`/`RangedAttack`/`MultiRangedAttack`) and Behaviours (`BuffDuringSkill`, `BuffAfterSkill`).
  - **Native `UnitMode[1]` Switching**: All `CastSkill*` & `ToggleSkill` skill mode/range/attack overrides execute purely through native `UnitMode[1]` + official `Nodes.SwitchMode` (for `CastSkill*`) or `ToggleSkill._switchToMode = 1` (for `ToggleSkill`).
  - **Static Native Ammo Counter**: `CastSkillWithLimitTimes` attaches `AbilityEventCounter` statically on `Mode[1]`'s `_attack` at prototype synthesis time (`_modeIndex = 1`, `_attackBlackboardModeIndex = 1`, `attack@trigger_time`), matching official `skchr_wisdel_3`.
- **Enemy construction, `preload` & `external_assets`**: Serves custom `LevelData.EnemyData` via `EnemyDB_TryGetById` & `EnemyDB_TryGetByRef` with vanilla `Enemy._sideTypeIndex` & `specific_block_mask`; feeds manifest `preload.{effects,projectiles,enemies,skins}` through `ResourceCollector` + `ResourceRouter.GetEnemyPath`; loads custom external Unity AssetBundles via `AssetBundle.LoadFromFile`.

### Module 7: `custom_runtime.{h,cpp}`, `custom_ep_system.{h,cpp}` & `custom_stage_system.{h,cpp}` — Generic Runtime Subsystems
- **`custom_runtime.{h,cpp}`**: Thin generic battle-lifecycle coordinator & `custom_snapshot` JSON telemetry / load report (all combat mechanics run natively through 2.8.01 components or event-driven QuickJS-NG).
- **`custom_ep_system.{h,cpp}`**: Pure-C++20 extensible custom elemental injury (`#6+`, `elementId >= 100`) side-table & full vanilla EP compatibility engine (Wandering Medic targeting Gap 1, `FilterUtil` 57/69 & `FilterIsInEpBreakRecoveryValidator` Gap 2, symmetric default mutual exclusion & `BlockElementDamage` preservation Gap 3, pre-clamp `ON_BEFORE_TRY_SET_EP_ZERO` Gap 4, `BattleFormula.CalculateDamage`-routed configurable `break_damage_type` / `breakDamageType`, and `>= 0.0s` break durations).
- **`custom_stage_system.{h,cpp}`**: Generic declarative & event-driven stage mechanics (`zones` with explicit `source_uid`/`sourceUid`, per-`(uid, buff_key)` overlapping buff refcounting & `dec_stack=true` safe detachment, and overlapping `tile_rewrite` deterministic replay on restore; directed/bidirectional `links`; deterministic 30Hz `stageSchedule` timer queue with `groupKey` cancellation; `meters` with explicit `reset_on_active_end`/`resetOnActiveEnd` defaulting `false`, pre-reset `max_reached`, and bidirectional `direction: "up" | "down" | ""` thresholds; and synchronous `stageRunTagged` reentrancy tags).

---

## 3. Verification & Quality Gates
1. **Build & Strict `/W4 /WX` Parity**: `build_linux.py` (Linux `clang-cl` cross-compile) and `build.ps1` (Windows native MSVC) share `sources.json`, auto-sync `ark_script_api.inl` → `ark-engine.d.ts` via `gen_ark_dts.py`, and compile every native `.cpp` cleanly under `/W4 /WX`.
2. **Static & Blueprint Gate**: `ark-battle/examples/verify_best_practices.py` validates the reference custom units (`char_custom_test1`, `char_custom_ember_cantor`, `char_krst`, `enemy_custom_cinder_crown`, `enemy_custom_arsenal_arbiter`) with `0 errors`, `0 warnings`, `tsc --strict`, zero-`tick` AST linting, and `arkbp.py verify`.
3. **30Hz Determinism & Subsystem Suites**:
   - `ark-battle/examples/verify_custom_elements.py` (declarative `custom_elements[]`, EP Compatibility Gaps 1–4, native `AbilityStandard::OnSpellStart` interruption, `w1 fast == w2 realtime` 0-diff).
   - `ark-battle/examples/verify_stage_mechanics.py` (`CustomStageSystem` declarative primitives + zero-`tick` Causal Echo Anchors, `w1 fast == w2 realtime` 0-diff).
   - Pure-native `CastSkill*` / `ToggleSkill` `UnitMode[1]` switching, static `AbilityEventCounter` ammo counting, pure-append coexistence, `Token._rechargeOnlyOnce`, custom `aura.range_id`, recursive `ActionNode`, and external `.ab` `AssetBundle.LoadFromFile` roundtrip verification.
