---
name: ark-native-hook
description: Step-by-step recipe manual for safely adding pure-C++20 MinHook hooks, IL2CPP ARK_METHOD/ARK_VALUE bindings, hot-path native controllers, and QuickJS-NG `ark.*` APIs to `ArkStudioPlayer.exe` (zero hardcoded RVAs, `/W4 /WX` clean, 30Hz deterministic, Linux+Windows parity).
---

# ArkBattle Pure-C++20 Native Hook & Engine Extension Skill

Use this skill whenever the engine needs a **generic, reusable native C++20 capability** inside `ark-battle/native/` (hooking an unhooked 2.8.01 IL2CPP method, extending native Unity `BasicSkill`/`Ability`/`Behaviour` assembly, adding a generic 30Hz hot-path controller, or extending `CustomEpSystem` / `CustomStageSystem`).

---

## 0. Core Principles & Tiered Decision Gate

1. **Use vanilla 2.8.01 abstractions directly**: Do not invent private C++ abstractions, routing tables, or JS wrappers around existing vanilla concepts. Official status effects flow directly through official `BuffDB` keys (see [buff-keys-reference.md](../../../docs/mechanics/status/buff-keys-reference.md)).
2. **Keep framework and examples decoupled**: Every C++ hook, manifest field, and controller in `ark-battle/native/` must be a general-purpose 2.8.01 engine primitive with zero unit- or boss-specific hardcoding.
3. **Full Linux + Windows component parity**: Populate all Unity components, VFX (`effect_key`, `override_effect_key`, `begin_effects`), audio (`audio_signal`), and UI fields (`talents`, `trait_description`, `skill.description`, `skill.icon_id`) cleanly regardless of headless Linux verification.
4. **Pick the lowest implementation tier**:
   - **Tier 1 (Declarative Native, 0 C++, 0 JS)**: 39-field `BuffData` + official `BuffDB` keys + 1,691 official `ActionNode`s + native `BasicSkill`/`Ability`/`Behaviour` assembly (use `ark-custom-operator`).
   - **Tier 2 (Event-driven QuickJS-NG, 0 C++)**: Use existing `ark.*` APIs in [ark-engine.d.ts](../../../ark-battle/native/ark-engine.d.ts) with zero `tick` polling.
   - **Tier 3 (C++ Native Hook — THIS SKILL)**: Edit `ark-battle/native/` only when a 2.8.01 IL2CPP method/component is not yet bound, or a generic 30Hz per-entity hot path belongs in C++ for performance and determinism.

---

## 1. File Map (`ark-battle/native/`)

| File | Purpose | When to Edit |
|---|---|---|
| `native_bindings.inl` | Signature-verified `ARK_METHOD`, `ARK_HOOK`, `ARK_VALUE` declarations (zero hardcoded RVAs) | When binding or hooking a 2.8.01 IL2CPP method/struct |
| `battle_types.h` | Startup-verified Win64 C++ mirrors of C# value types (`FP`, `Modifier`, `AttackInfo`, `ContextSnapshot`, `TileOptions`) | When a new C# value-type struct is passed by pointer/value in a hook |
| `battle_hooks.{h,cpp}` | Single authoritative `BattleHookBus` (MinHook trampolines + `IBattleHookListener` priority bus) | When adding a new `ARK_HOOK` |
| `custom_manifest.{h,cpp}` | Pure-data `ark-custom-manifest-v2` JSON AST & parser (`nlohmann/json`): 39-field `BuffData`, recursive `ActionNode` / `ActionNode[]`, multi-skill `skills[]`, `Character`/`AttackProfile`/`Aura`/`Token`/`Trap`/`Enemy` specs, `custom_elements`, `preload`, `external_assets`, `RangeDB`, `stage_mechanics` | When adding generic declarative manifest fields matching 2.8.01 data structures |
| `custom_injector.{h,cpp}` | Pre-battle IL2CPP DB/Deck/Character/Token/Trap/Enemy injection (`UnitMode[0..1]`, `BattlePlayerData.characters[]` append, `ResourceCollector` + `AssetBundle.LoadFromFile`, recursive `ActionNode` instantiation, `BattleController.CreateSkill` native `BasicSkill`/`Ability`/`Behaviour` assembly, full 39-field `BuffData` & UI/VFX/Audio population, RAII GC roots) | When injecting managed 2.8.01 data or extending native Unity component assembly |
| `custom_ep_system.{h,cpp}` | Extensible custom elemental injury (`#6+`, `elementId >= 100`) & vanilla EP compatibility layer (Gaps 1–4 + opt-in independent bars) | When extending generic EP rules (must satisfy the 10-point contract in `ark-custom-element`) |
| `custom_stage_system.{h,cpp}` | Generic stage mechanics (`zones` with `source_uid`, per-`(uid, buff_key)` overlapping refcount & `tile_rewrite` replay; `links`; 30Hz `stageSchedule` timer queue; `meters` with `reset_on_active_end`, pre-reset `max_reached` & bidirectional thresholds; `stageRunTagged`) | When extending generic stage spatial/timer/meter primitives |
| `custom_runtime.{h,cpp}` | Generic battle-lifecycle coordination & `custom_snapshot` JSON telemetry / load report | When adding generic runtime lifecycle hooks or telemetry |
| `script_engine.{h,cpp}` | Embedded QuickJS-NG VM, generic `ScriptApi::*` implementations, policy-free `checkBuildable` event forwarding, and O(1) generic 30Hz hot-path controllers | When implementing a new generic `ScriptApi::*` function, discrete event, or 30Hz hot-path controller |
| `ark_script_api.inl` | Single Source of Truth for `ark.*` registrations & 2.8.01 enums (expanded by `script_engine.cpp` and auto-synced into `ark-engine.d.ts` by `gen_ark_dts.py` on every build) | Only registration file to edit when adding an `ark.*` API or enum |
| `ark-engine.d.ts` | Strict TypeScript definitions (`ArkGlobalApi` auto-generated from `ark_script_api.inl`; snapshot/event interfaces maintained manually) | When adding/updating snapshot or event interface types |
| `il2cpp_helpers.h` | Shared inline IL2CPP helpers (`UnboxOr`, `ReadStrOr`, `ReadUid`, `SetRef`, `SetStr`, `SetEnumField`, `GetEnumField`, `GetBattleController`) | Reuse instead of duplicating anonymous helpers |
| `sources.json` | Single source of truth for compiled `.cpp` / MinHook / QuickJS files (read by both `build_linux.py` and `build.ps1`) | Only when adding/removing a `.cpp` file |

**Read-only paths**: official Arknights PC client directory (`ARKSTUDIO_CLIENT_DIR`). Never write temporary files to `/tmp`.

---

## 2. Step-by-Step 6-Stage Cookbook

### Stage 1 — Verify Exact 2.8.01 Signatures, Namespaces & Enums

Verify exact declaring namespace, class, method name, return type, parameter types, field names, and enum underlying types against `analysis/il2cpp/dump.cs` and `docs/mechanics/` before writing code:

```bash
grep -n "class Entity.EPController\|OnElementBreak\|SetEpInternal" analysis/il2cpp/dump.cs -A 25
grep -rn "EPController\|SetEpInternal" docs/mechanics/ --include="*.md"
```

**Verified 2.8.01 Component Namespaces**:
- `Torappu.Battle`: `BattleController` (`CreateSkill(string)`), `CastSkill`, `CastSkillWithLimitTimes`, `CastSkillWithSuspendable`, `ToggleSkill`, `ReplacementSkillFixed`, `PassiveSkill`, `BuffData`, `DamageType`, `ElementType`
- `Torappu.Battle.Skills`: `BuffDuringSkill`, `BuffAfterSkill`
- `Torappu.Battle.Abilities`: `ActiveBuffAbility`, `ActiveAbilityWrapper`, `PassiveBuffAbility`, `CharacterNonPhysicsAuraAbility`, `AuraAbilityRealCheck`, `GlobalAuraAbility` (+ `InAttackRangeTargetValidator` with `_forceTick=true`), `AbilityEventCounter`, `MeleeAttack`, `MultiMeleeAttack`, `RangedAttack`, `MultiRangedAttack`, `Heal`, `RangedHeal`, `EmptyAbility`
- `Torappu`: `SkillType` (`PASSIVE=0, MANUAL=1, AUTO=2`), `SkillDurationType` (`NONE=0, AMMO=1`), `SpType` (`NONE=0, INCREASE_WITH_TIME=1, INCREASE_WHEN_ATTACK=2, INCREASE_WHEN_TAKEN_DAMAGE=4, ATTACK_OR_DAMAGE=6, ALL=7, NEVER_USE=8` [spec: `"PASSIVE"`]), `LifeType` (`byte`: `IMMEDIATELY=0, LIMITED=1, INFINITY=2, CUSTOM=3`)
- Nested on `BuffData`: `BuffData.OverrideType` (`int32`: `DEFAULT=0, STACK=1, UNIQUE=2, EXTEND=3, EXTEND_TIME=4`), `BuffData.StatusResistable` (`byte`: `NO=0, YES=1, AUTOMATIC=2`)

**IL2CPP Type-String Spelling Rules for `native_bindings.inl`**:
- **Images**: `Assembly-CSharp` (`Torappu.Battle.*`, `Torappu.CharacterData`, `Torappu.LevelData`, `Torappu.EnemyDB`), `Torappu.Common` (`Torappu.FP`, `Torappu.PlayerSide`, `Torappu.Resource.*`), `ThirdPartyAssembly` (`ObscuredInt`/`ObscuredFloat`), `UnityEngine.CoreModule` (`Vector2`/`Vector3`/`GameObject`/`Object`), `mscorlib` (primitives, `System.Array`, `System.Delegate`).
- **Nested classes**: Use `+`, never `.` (e.g. `"Torappu.Battle.Deck+TokenCard"`, `"Torappu.LevelData+EnemyData"`).
- **Primitives**: `System.Void`, `System.Boolean`, `System.Int32`, `System.UInt32`, `System.Int64`, `System.Single`, `System.Double`, `System.String`, `System.Object`.
- **`ref` / `out` parameters**: Append `&` (e.g. `"Torappu.Battle.Modifier&"`, `"Torappu.LevelData+EnemyData&"`).
- **Zero-parameter methods**: Pass `""`.

---

### Stage 2 — Declare Bindings in `native_bindings.inl`

Every method called goes in `ARK_METHOD`; every method hooked goes in `ARK_HOOK`; every mirrored C# value-type struct goes in `ARK_VALUE`.

```cpp
// Calling an instance or static C# method (required for overloaded methods)
ARK_METHOD(DeckRechargeTokenByKey, "Assembly-CSharp", "Torappu.Battle.Deck",
           "RechargeToken", false, "System.Void",
           "System.String,System.Int32,Torappu.Battle.Deck+Card+RechargeTiming,System.Boolean")

// Hooking a C# method with MinHook (startup resolves exact VA by signature, throws if mismatched)
ARK_HOOK(BattleControllerCreateSkill, "Assembly-CSharp", "Torappu.Battle.BattleController",
         "CreateSkill", false, "Torappu.Battle.BasicSkill", "System.String")

// Startup-verifying a mirrored C# value-type struct (field offsets are BOXED offsets = unboxed + 16)
ARK_VALUE("Assembly-CSharp", "Torappu.Battle.BattleFormula+AttackInfo", 40, 8,
          "damageType:Torappu.Battle.DamageType:16,originAtk:Torappu.FP:24,...")
```

> `HookId` is only for `runtime.BoundHookAddress(HookId::...)`; `MethodId` is only for `runtime.FindBoundMethod(MethodId::...)`. To both hook and call a method independently, register both an `ARK_HOOK` and an `ARK_METHOD` (or expose an `InvokeOriginal*` helper on `BattleHookBus`).

---

### Stage 3 — Wire the MinHook Trampoline in `battle_hooks.{h,cpp}`

#### Win64 IL2CPP Function-Pointer ABI Rules
1. **Hidden trailing parameter**: Every IL2CPP managed method (instance and static) takes a trailing `const il2cpp::Method* m` on Win64.
2. **`this` pointer**: Instance methods take `il2cpp::Object* self` as arg 0; static methods omit `self`.
3. **Reference types** (`Entity`, `string`, `Tile`, arrays, lists): `il2cpp::Object*`.
4. **Enums**: Match `dump.cs` underlying type (`std::int32_t` for `int`, `std::uint8_t` for `byte` like `LifeType` and `StatusResistable`).
5. **`ref` / `out` parameters**: Pointer (`Modifier&` → `Modifier*`, `bool&` → `bool*`, `out EnemyData` → `il2cpp::Object**`).
6. **Value-type returns** (`FP` = 8B, `GridPosition` = 8B, `Vector2` = 8B): Returned by value; structs > 8B (e.g. `Vector3` = 12B) use hidden `sret` pointer — prefer hooking `void`/primitive/8B-return methods.
7. **Exception firewall**: Wrap every listener loop inside `Hook*` with `try { ... } catch (const std::exception& e) { bus.RecordError("tag", e.what()); } catch (...) {}` so no C++ exception escapes into IL2CPP.

#### Canonical Trampoline Template

**In `battle_hooks.h`**:
```cpp
// In IBattleHookListener:
virtual void OnMyHookPost(il2cpp::Object* /*self*/, std::int32_t /*arg*/) {}
virtual void OnMyHookOverride(il2cpp::Object* /*self*/, std::int32_t /*arg*/,
                              std::optional<bool>& /*out_result*/) {}

// In BattleHookBus private:
using MyHookFn = bool (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
static bool HookMyMethod(il2cpp::Object* self, std::int32_t arg, const il2cpp::Method* m);
MyHookFn orig_my_method_ = nullptr;
```

**In `battle_hooks.cpp`**:
```cpp
QueueBinding(runtime, HookId::MyMethod, &HookMyMethod, orig_my_method_, "Owner.MyMethod");

// Override Hook (1-branch fast path when custom_active_ == false):
bool BattleHookBus::HookMyMethod(il2cpp::Object* self, std::int32_t arg, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self && !bus.listeners_.empty()) {
        std::optional<bool> overridden;
        for (const auto& entry : bus.listeners_) {
            try {
                entry.listener->OnMyHookOverride(self, arg, overridden);
                if (overridden.has_value()) return *overridden;
            } catch (const std::exception& e) {
                bus.RecordError("Owner.MyMethod", e.what());
            } catch (...) {}
        }
    }
    return bus.orig_my_method_ ? bus.orig_my_method_(self, arg, m) : false;
}

// Post Hook:
void BattleHookBus::HookMyPost(il2cpp::Object* self, il2cpp::Object* arg, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_my_post_) bus.orig_my_post_(self, arg, m);
    if (bus.custom_active_ && self && !bus.listeners_.empty()) {
        for (const auto& entry : bus.listeners_) {
            try {
                entry.listener->OnMyHookPost(self, arg);
            } catch (const std::exception& e) {
                bus.RecordError("Owner.MyPost", e.what());
            } catch (...) {}
        }
    }
}
```
For reentrant methods (e.g. `ApplyModifier`, `SetHpInternal`), track nesting depth with `DepthGuard guard(bus.my_depth_);`.

---

### Stage 4 — Safe IL2CPP Reflection & Native Unity Assembly Recipes

1. **Calling a bound method (value, reference, `out` args)**:
   ```cpp
   Object* deck = rt.Call(bc, "get_unitManager");

   std::int32_t count = 1, timing = 0;
   bool refresh = false;
   std::array<void*, 4> args{rt.NewString(key), &count, &timing, &refresh};
   rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckRechargeTokenByKey), args);

   Object* out_data = nullptr;
   std::int32_t level = 0;
   std::array<void*, 3> eargs{rt.NewString(id), &level, &out_data};
   Object* ok_box = rt.Call(enemy_db, rt.FindBoundMethod(native::MethodId::EnemyDbTryGetByIdCall), eargs);
   bool ok = ok_box && *static_cast<const bool*>(rt.Unbox(ok_box));
   ```
   > Reference types (`Object*`, `string`) pass directly in `args[i]`; value types pass `&val`; `out`/`ref` parameters pass the address of the local target variable (`&out_data`).

2. **Mutating nested C# value-type struct fields without hardcoded offsets**:
   ```cpp
   Object* boxed = rt.GetFieldValue(owner, "m_originBuildableCondition");
   auto* cls = rt.GetObjectClass(boxed);
   rt.SetField<bool>(boxed, "_excludeOccupiedByWalkEnemy", true);
   rt.SetField(owner, "m_originBuildableCondition", rt.Unbox(boxed), rt.ValueSize(cls));
   ```

3. **Reading & writing `ObscuredInt` / `ObscuredFloat`**:
   ```cpp
   std::int32_t val = 0;
   if (Object* box = rt.GetFieldValue(card, "<maxDeckStackCnt>k__BackingField")) {
       if (Object* dec = rt.Call(box, "GetDecrypted")) {
           val = *static_cast<const std::int32_t*>(rt.Unbox(dec));
       }
   }
   std::int32_t v = 4;
   std::array<void*, 1> a{&v};
   Object* ob = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ObscuredFromInt32), a);
   auto* fcls = rt.FieldClass(rt.GetObjectClass(obj), "maxDeckStackCnt");
   rt.SetField(obj, "maxDeckStackCnt", rt.Unbox(ob), rt.ValueSize(fcls));
   ```

4. **Unit, Skill & Preload Injection Architecture**:
   - **Unit synthesis**: Build clean `GameObject`s with `Character` / `Token` / `Trap`, `UnitMode[0]` (and `UnitMode[1]` for skill range/attack overrides or ammo), real attack abilities, visual skin bindings, and append custom operators to `BattlePlayerData.characters[]` (`skills: []` + `selected_skill_slot == 0` sets `mainSkill = nullptr`).
   - **Skill & Ability assembly (`BattleController.CreateSkill`)**: Assemble the selected slot on a fresh `UnityEngine.GameObject` with the exact official `BasicSkill` subclass (`CastSkill`, `CastSkillWithLimitTimes` with `AbilityEventCounter` statically mounted on `Mode[1]`'s `_attack` matching `skchr_wisdel_3`, `CastSkillWithSuspendable`, `ToggleSkill` with `_switchToMode = 1`, `ReplacementSkillFixed`, `PassiveSkill`), real Abilities (`ActiveBuffAbility`, `ActiveAbilityWrapper`, `PassiveBuffAbility`, `CharacterNonPhysicsAuraAbility`, `ConstBoxRange` + `AuraAbilityRealCheck`, `GlobalAuraAbility` + `InAttackRangeTargetValidator`, attack abilities), and Behaviours (`BuffDuringSkill`, `BuffAfterSkill`). Skill mode/range/attack overrides use `UnitMode[1]` + `Nodes.SwitchMode` / `ToggleSkill._switchToMode = 1`.
   - **Recursive `ActionNode` & 39-field `BuffData`**: Recursively deserialize `kind: "action_node"` / `"action_node_array"` (`IfElse`, `IfConditions`, `ForEachTargetInRange`, `RandomAction`) and populate all 39 canonical `BuffData` fields plus UI/VFX/Audio metadata.
   - **Token/Enemy/Preload**: Bind explicit `Token`/`Trap` fields (`Token._rechargeOnlyOnce`, `token_or_host_key`, `on_born_buff_keys`, etc.) and independent `Enemy` fields (`side_type_index`, `specific_block_mask`, `can_not_exit`, `not_count_in_total`, `mark_unharmful`, `dont_log_in_stats`). Forward `Tile.CheckBuildable` / `Deck.Card.CheckBuildable` / `Tile.LocateCharacter` to QuickJS `checkBuildable` when registered. Feed `preload` through `ResourceCollector` + `ResourceRouter.GetEnemyPath` and `external_assets` through `AssetBundle.LoadFromFile`.

5. **GC Root Discipline**:
   - Never store raw `il2cpp::Object*` across frames without holding a `rt.Root(obj)` handle released via `rt.Unroot(handle)` in `Clear()` / `Reset()`.
   - Prefer storing `std::uint32_t entity_uid` (`Entity.get_instanceUid()`) and resolving the live `Object*` on demand.

---

### Stage 5 — Exposing to QuickJS-NG (`script_engine.cpp` + `ark_script_api.inl`)

1. **Configure in JS, run 30Hz hot loops in C++**: Store trajectory/pursuit/watch config in C++, run 30Hz math in C++, and emit discrete JS callbacks only on rare events (`projectileBounce`, `projectileCustomHit`).
2. **O(1) fast-path gate on hot hooks**:
   ```cpp
   if (!active_ || watched_units_.empty()) return;
   const auto it = watched_units_.find(uid);
   if (it == watched_units_.end()) return;
   ```
3. **Strict determinism (`fast` vs `realtime` 0-diff)**:
   - Never iterate `std::unordered_map` / `std::unordered_set` when applying gameplay effects — collect and sort by `uid` or use `std::map<std::uint32_t, ...>`.
   - Never use wall clock, `std::rand()`, or render-frame timers for combat logic — use fixed `1.0 / 30.0` or the `FP deltaTime` from `BattleController.OnTick`.
   - Clear every C++ container and flag in `Reset()` / `Clear()`.
4. **Single-place registration (`ark_script_api.inl` → `ark-engine.d.ts`)**:
   - Implement `ScriptApi::Foo` in `script_engine.cpp`, then add one `ARK_JS_FN(...)` or `ARK_JS_ENUM_*` entry in `ark-battle/native/ark_script_api.inl`. Both `build_linux.py` and `build.ps1` run `gen_ark_dts.py` automatically to sync `interface ArkGlobalApi` in `ark-engine.d.ts`.

---

## 3. Mandatory 5-Point Verification Gate

1. **Cross-compile & sync `ArkStudioPlayer.exe`**:
   ```bash
   ark-battle/.venv/bin/python ark-battle/native/build_linux.py
   ```
2. **Strict `/W4 /WX` zero-warning check** on every modified `.cpp` (remove temporary `.obj` afterward):
   ```bash
   python3 -c '
   import subprocess, sys
   sys.path.insert(0, "ark-battle/native")
   import build_linux as bl
   files = ["battle_hooks.cpp", "custom_manifest.cpp", "custom_injector.cpp", "custom_ep_system.cpp", "custom_stage_system.cpp", "custom_runtime.cpp", "script_engine.cpp"]
   for fn in files:
       if not (bl.NATIVE_DIR / fn).exists():
           continue
       obj = bl.BUILD_DIR / f"w4_{fn}.obj"
       cmd = [
           "/usr/bin/clang-cl-19", "--target=x86_64-pc-windows-msvc", "/nologo", "/utf-8",
           "/c", "/std:c++20", "/O2", "/EHsc", "/MD", "/W4", "/WX",
           "-Wno-nonportable-include-path", "-Wno-microsoft-include",
           "-Wno-ignored-attributes", "-Wno-missing-field-initializers",
           f"/imsvc{bl.XWIN}/crt/include", f"/imsvc{bl.XWIN}/sdk/include/ucrt",
           f"/imsvc{bl.XWIN}/sdk/include/um", f"/imsvc{bl.XWIN}/sdk/include/shared",
           f"/I{bl.MINHOOK}/include", f"/imsvc{bl.TOOLCHAIN}", f"/imsvc{bl.QUICKJS}",
           f"/I{bl.NATIVE_DIR}", f"/Fo{obj}", str(bl.NATIVE_DIR / fn),
       ]
       r = subprocess.run(cmd, capture_output=True, text=True)
       obj.unlink(missing_ok=True)
       if r.returncode != 0:
           print("FAIL", fn, r.stdout, r.stderr); sys.exit(1)
       print("OK /W4 /WX:", fn)
   '
   ```
3. **`sources.json` & `tsc --strict` check**: Ensure new/removed `.cpp` files are updated in `ark-battle/native/sources.json`, and validate JS/TS scripts against `ark-engine.d.ts` with `tsc --noEmit --strict --allowJs --checkJs --target ES2022`.
4. **Concurrent 30Hz Determinism Test (`w1 fast` vs `w2 realtime`)**:
   - Verify assertions from independent engine sources (`s.state()` + `BattleTracer`), include negative/edge cases and consecutive-battle state isolation, and assert `errors == []`, `checkpoint_diffs_count == 0`, `snapshot_equal == true`.
5. **Process cleanliness**:
   ```bash
   pgrep -af "ArkStudioPlayer|wineserver|Xvfb" || echo "CLEAN"
   ```

---

## 4. 2.8.01 ABI & Engine Pitfalls Checklist

| # | Pitfall | Symptom | Fix |
|---|---|---|---|
| 1 | Missing trailing `const il2cpp::Method*` in Hook typedef | Instant crash or corrupted last arg | Always add `const il2cpp::Method* m` as final parameter |
| 2 | Passing `HookId` into `rt.FindBoundMethod(...)` | Compile error | `FindBoundMethod` takes `MethodId`; declare an `ARK_METHOD` too |
| 3 | Uncaught C++ exception inside a MinHook trampoline | Silent process abort | Wrap all listener calls in `try { ... } catch (...)` |
| 4 | Iterating `unordered_map<Object*, ...>` during tick | `fast` vs `realtime` diff mismatch | Sort by `uint32_t uid` or use `std::map<std::uint32_t, ...>` |
| 5 | Storing raw `Object*` across frames without `Root()` | Random GC crash mid-battle | Store `uint32_t uid` or hold RAII `RootHandle` + `Unroot` in `Clear()` |
| 6 | Calling `rt.Call(obj, "OverloadedMethod", args)` | Runtime ambiguous-overload throw | Bind exact overload via `ARK_METHOD` in `native_bindings.inl` |
| 7 | Calling QuickJS on every frame for every unit/projectile | Severe FPS/step slowdown | Configure once from JS; execute 30Hz kinematics in C++ |
| 8 | Writing `m_epArray[elem]` for `elem >= 6` | C# `IndexOutOfRangeException` | Route `elem >= 6` into C++ side table (`custom_ep_[uid][elem]`) |
| 9 | Forgetting to clear state in `Reset()` / `Clear()` | Second battle inherits stale UIDs/hooks | Reset every map/set/flag in `Clear()` / `Reset()` |
| 10 | Passing raw value instead of `&val` in `rt.Call` `args` | Corrupted int/float/bool in C# | Value types pass `&val`; `Object*` reference types pass `obj` directly |
| 11 | Assuming every entry in `unitManager.get_characters()` is a `Character` | Ally-side `Enemy` throws on `get_sp`/`get_skill` | Check `rt.IsInstance(u, char_cls)` before calling `Character`-only getters |
| 12 | Looking up `Ability` or `Skill.Behaviour` in `"Torappu.Battle"` | `FindClass` returns `nullptr` | `BasicSkill` subclasses live in `Torappu.Battle`; `BuffDuringSkill`/`BuffAfterSkill` in `Torappu.Battle.Skills`; Abilities in `Torappu.Battle.Abilities` |
| 13 | Wrong enum integer or underlying size (`byte` vs `int32`) | Wrong skill mode, frame-0 expiry, or neighbor-field corruption | Check `dump.cs` exact values & sizes (`LifeType` and `StatusResistable` are `byte`) |
| 14 | Maintaining a separate post-`orig` `cur_frame_++` counter | Off-by-1 drift vs `BattleTracer` | Read authoritative static clock `rt.CallStatic(bc_cls, "get_fixedFrameCnt")` |
| 15 | Conflating enemy `INVISIBLE (9)` with ally `CAMOUFLAGE (17)` | Anti-stealth fails on enemies | Use `TargetOptions` (`_abnormalFlag = 9`) for anti-invisible; `_forceIgnoreCamouflage` is strictly for ally camouflage |
| 16 | Calling `Ability.ResetCooldown` while `get_isCasting()` is true | Post-delay coroutine overwrites cooldown on finish | Call `Ability.DoFinish(INTERRUPTED=1, false)` first when `get_isCasting()` is true |
| 17 | Reading `Character.isInSkillState` for `CastSkillWithSuspendable` | Reports `false` while skill is active | Check `BasicSkill.isAffecting` / `op_triggerable` |
| 18 | Setting `triggerInterval > 0` with `triggerLifeType = LIMITED (1)` and `triggerCnt = 0` | Periodic `ON_BUFF_TRIGGER` never fires | Set `triggerLifeType = LifeType.INFINITY (2)` when `trigger_interval > 0` |
| 19 | `Nodes.LuaNode._luaActionName` missing `"ark.js."` prefix, or calling `clearRawCostOverride()` inside `characterBorn` | `actionNode` skipped; or 0-cost card deducts full DP (`BuildCharacter` deducts cost after `OnBorn`) | Prefix `LuaNode` action names with `"ark.js."`; defer `clearRawCostOverride()` to a later event |
| 20 | Cancelling an `Ability` inside `StartCastingInternal` / `OnCastStart` | `_DoCast()` still runs right after returning | Intercept at `AbilityStandard.OnSpellStart`, call `Ability.DoFinish(reason, resetCd)` after listeners return, and return `false` |
| 21 | Calling `Ability.get_instanceUid()` expecting the ability's own UID | Returns owner Entity's UID | Use `Ability.get_abilityUniqueId()` (`AbilityGetAbilityUniqueId`) |
| 22 | Returning `>= 6` from `Entity.get_minEpType()` / `get_minEpTypeToShow()` | C# `IndexOutOfRangeException` in `epArrayToShow[6]` | Keep custom `100+` targeting in `get_minEpRatio` + `FilterUtil` hooks |
| 23 | Confusing `Modifier.TargetType.EP` (`5`) or `Buff.Event.ON_BUFF_TRIGGER` (`2`) | Silent filter mismatch | Verify exact enum ints in `analysis/il2cpp/dump.cs` (`TargetType.EP=5`, `ON_BUFF_TRIGGER=2`, `ON_BEFORE_TRY_SET_EP_ZERO=46`) |
| 24 | Calling `BattleController.get_fixedFrameCnt` as an instance method | Silently throws and falls back to `0` | Always call via `rt.CallStatic(bc_cls, "get_fixedFrameCnt")` |
| 25 | Treating every unit in `UnitManager.get_enemies()` as a hostile `Enemy` | Ally-owned `side=ENEMY` `Token`s (e.g. Stainless S3 `token_10027_ironmn_pile3`) get misclassified | Check `IsAssignable(Enemy, cls)` separately from `BObject.side`, and scan `characters` + `enemies` + `neutralUnits` |

---

## 5. Verified 2.8.01 Engine Subsystems & Scope Boundaries

### 5.1 Reusable 2.8.01 Native Subsystems
- **Entity / Allegiance Taxonomy**: `Token` (`ProfessionCategory.TOKEN=128`, `EntityCategory.DEFAULT=1` or `TRAP_OR_ITEM=2`), `Trap : Token` (`ProfessionCategory.TRAP=256`), and `Enemy`-backed neutral/ally movers (`_sideTypeIndex`: `ALLY=0`, `ENEMY=1`, `NEUTRAL=2`; `_specificBlockMask`; independent `can_not_exit` / `not_count_in_total` / `mark_unharmful` / `dont_log_in_stats`).
- **Unity Box2D Physics (`BounceEnemy` family)**: `MarblesLikeEnemy` (`bounciness=1.0`, `friction=0.2`), `InteractableBounceEnemy` / `RO4DLC2BounceEnemy`, `FootballEnemy`.
- **30Hz Hot-Path Controllers**: `ark.setUnitPursuit` (`Enemy._MoveByRoute`) and `ark.setProjectileTrajectory` (`Projectile.OnTick`: `orbit` / `rebound` / `boomerang`).
- **Deck, Cost & Dynamic Map Primitives**: `BattleCostManager` (`AddCostTimerModifier`, `ModifyMinCost`, `ModifyMaxCost`), `DeckRawCostOverrideManager`, `BattleController.SortDeckRuntime`, `moveCardToIndex`, `Deck.ForceRechargeToken`, `Tile.RewriteOptions` / `RestoreOptions` + `Map.UpdatePassableMap` / `UpdateRoutes`.
- **Side-Table Extensions**: `CustomEpSystem` (`#6+` custom elements in `custom_ep_system.{h,cpp}`, plus opt-in `independent_bars_global_` scaffold) and `CustomStageSystem` (`custom_stage_system.{h,cpp}`).

### 5.2 Realistic Scope Boundaries
- **Practical**: Lightweight custom Unity Overlay / IMGUI panels; simple discrete extra inputs queued into `BattleController.OnTick` for 30Hz determinism.
- **Out of Scope**: Full RTS/MOBA/twin-stick micro control rewrites; full-battle managed-heap time-rewind snapshots; rewriting `UnitManager`'s binary ally/enemy bucket architecture for 3+ mutually hostile factions; making a `Character` act as a continuous-walking `Enemy` with push/pull physics.
