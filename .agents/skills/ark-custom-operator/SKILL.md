---
name: ark-custom-operator
description: Design, synthesize, statically lint, dynamically verify in 30Hz Arknights combat, and export Windows-portable custom operators & multi-phase bosses from natural language using the pure-C++20 ark-custom-operator MCP / CLI toolchain (`ark-custom-manifest-v2`).
---

# Ark Custom Operator & Multi-Phase Boss — Pure-C++20 NL→Blueprint Synthesis Skill

Use this skill whenever designing, implementing, debugging, or verifying a **custom Arknights operator** or **multi-phase boss** from a natural-language specification. The pipeline compiles declarative specs into **pure-data `ark-custom-manifest-v2` JSON bundles** executed natively inside `ArkStudioPlayer.exe` by our **Pure-C++20 + MinHook + IL2CPP Reflection** engine ([NATIVE_ENGINE_DESIGN.md](../../../ark-battle/native/NATIVE_ENGINE_DESIGN.md)) — with zero `xlua.hotfix`, zero hardcoded RVAs, zero Lua codegen, and identical 30Hz behavior on Linux Wine `ark-battle` and native Windows `ArkStudioPlayer.exe`.

---

## 0. 核心设计原则

1. **原版有的用原版，不干预、不伪装、不包装、不翻译**：
   - 凡是 2.8.01 原生已有的技能组件、Buff 机制、异常状态与 `ActionNode`，直接使用原版概念与官方 `BuffDB` 键（详见第 1 节），不为原版机制发明私有包装层或私有路由。
2. **框架与案例严格解耦**：
   - C++ 引擎层只承载通用、数据驱动的 2.8.01 基础设施，不包含任何具体干员、技能或 Boss 的专属硬编码逻辑。
3. **Linux 无头验证与 Windows 端完整表现一致**：
   - 导出的纯数据包直接运行于 Windows `ArkStudioPlayer.exe`，所有视觉特效（`effect_key`、`override_effect_key`、`begin_effects`、`projectile_key`）、音效（`audio_signal`）、UI 文本与图标（`talents`、`trait_description`、`skill.description`、`skill.icon_id`）均须完整填写。
4. **分层实现顺序（优先原生声明式）**：
   - **首选（纯声明式原生，0 QuickJS）**：完整 39 字段 `BuffData` + 官方 `BuffDB` 键 + 官方 1,691 个 `ActionNode`（支持递归嵌套）+ 原生 `BasicSkill` / `Ability` / `Behaviour` + 原生 `RangeDB` + `tokens[]`/`traps[]` + `custom_elements[]` / `stage_mechanics`。能用原版组件表达的机制直接用声明式实现。
   - **次选（事件驱动 QuickJS-NG，零 `tick` 轮询）**：仅当机制超出原版 `ActionNode` 表达范围（如跨实体 2D 几何、出手级拦截 `abilityCastStart`、`beforeApplyModifier`/`calculateDamage` 原地改写、自定义部署/叠放策略 `checkBuildable`、动态地形改写、手牌费用元规则、C++ 热路径运动控制 `setProjectileTrajectory`/`setUnitPursuit`、30Hz 延时队列 `stageSchedule`）时使用。脚本内直接调用原生伤害/Buff/EP 接口，不重算原版公式，不使用 30Hz `tick` 轮询战斗循环。

---

## 1. 官方 2.8.01 `BuffDB` 常用状态索引

施加以下原版状态时，在 `ActionNode`（`CreateBuffById`）或 QuickJS（`ark.addBuff(target, key, source, bb)`）中直接传入官方 `BuffKey` 与官方黑板键，以完整复用原生特效、音效、法抗削减与状态抵抗结算（已核对 2.8.01 `buff_table.json` 与 [buff-keys-reference.md](../../../docs/mechanics/status/buff-keys-reference.md)）：

| 官方状态 / 词条 | 官方 `BuffKey` | 核心黑板键（`blackboard`） | 原生派生效果与表现 |
|---|---|---|---|
| **寒冷（我方→敌方）** | `"c2e_cold"` | `"cold"` = 持续秒数 | `StatusResistable=1 (YES)`；自动挂 `c2e_cold[debuff]`（攻速 `-30`）；叠 2 层自动触发 `c2e_freeze[holder]` → `c2e_freeze` |
| **直接冻结（我方→敌方）** | `"c2e_freeze[double_cold][freeze_key]"` | `"c2e_freeze"` = 持续秒数 | `StatusResistable=1 (YES)`；自动派生 `c2e_freeze`（法抗 `-15`、`OverrideEffectKey="buff_frozen_to_enemy"`、`AudioSignal="c2e_freeze"`） |
| **寒冷（敌方→我方）** | `"e2c_cold"` | `"freeze"` = 持续秒数 | `OverrideEffectKey="buff_cold"`、`StatusResistable=1 (YES)`、攻速 `-30`；重复受寒转为 `e2c_freeze` |
| **冻结（敌方→我方）** | `"e2c_freeze"` | `"freeze"` = 持续秒数 | `OverrideEffectKey="buff_frozen"`、`StatusResistable=2 (AUTOMATIC)` |
| **晕眩** | `"stun"` | `"stun"` = 持续秒数 | `OverrideEffectKey="buff_stun"`、`StatusResistable=2 (AUTOMATIC)`、`AbnormalFlag.STUNNED(0)` |
| **沉默** | `"silence"` | `"silence"` = 持续秒数 | `OverrideEffectKey="buff_silence"`、`StatusResistable=2 (AUTOMATIC)`、`AbnormalFlag.SILENCED(12)` |
| **沉睡** | `"sleep"` | `"sleep"` = 持续秒数 | `OverrideEffectKey="buff_sleep"`、`StatusResistable=2 (AUTOMATIC)`、`AbnormalCombo.SLEEPING(0)` |
| **停顿** | `"sluggish"` / `"sluggish[inf]"` | `"sluggish"` = 持续秒数（限时版） | `OverrideEffectKey="buff_sluggish"`、`StatusResistable=2 (AUTOMATIC)`、移速 `FINAL_SCALER -0.8` |
| **恐惧** | `"fear"` | `"fear"` = 持续秒数 | `OverrideEffectKey="common_buff_fear"`、`StatusResistable=1 (YES)`、`AbnormalFlag.FEARED(33)` |
| **小睡** | `"doze"` / `"doze[inf]"` | `"doze"` = 持续秒数（限时版） | `OverrideEffectKey="buff_doze"`、`StatusResistable=1 (YES)`、`AbnormalFlag.DOZE(43)` |
| **麻痹叠层** | `"palsy[stack]"` | `palsy_resistance_timer.interval = 10.0` | `OverrideType=STACK(1)`（上限 3）、`OverrideEffectKey="common_061_numb_01"`、自动派生抵抗衰减与普攻打断 |
| **庇护（比例减伤）** | `"damage_resistance[inf]"` / `"damage_resistance[limit]"` | `"damage_resistance"` = 比例；限时版加 `"damage_resistance[limit]"` = 秒数 | `OverrideKey="damage_resistance[bonus]"`（同名取高，物/法减伤） |
| **脆弱（增伤）** | `"weak[inf]"` / `"weak[limit]"` | `"damage_scale"` = 比例；限时版加 `"weak[limit]"` = 秒数 | `OverrideKey="weak[bonus]"`（同名取高，物/法/真伤增伤）；限时版带 `OverrideEffectKey="buff_weak[limit]"` |

> 更多官方 `BuffDB` 键（如 `weak[phy/magic/ep][*]`, `damage_reduce_*`, `encourage[*]`, `limit_bonus[*]`, `attr_down[atk]`, `status_resistance[*]`, `mass_loss`, `nightmare`, `disarmed_combat`）请查阅 [buff-keys-reference.md](../../../docs/mechanics/status/buff-keys-reference.md)。

---

## 2. 2.8.01 原生单位与技能装配架构

### 2.1 原生单位合成与技能装配（`BattleController.CreateSkill`）

自定义干员、召唤物与装置均由空白 `GameObject` 直接挂载原生 `Character` / `Token` / `Trap` + `UnitMode[0]`（以及技能需要覆盖范围/攻击或使用弹药时的 `UnitMode[1]`）+ 真实攻击能力（`MeleeAttack` / `RangedAttack` / `Heal` / `RangedHeal` / `EmptyAbility`）+ 外观（支持官方干员/皮肤键 `skin_id`，或独立打包的裸外部 Spine 3.8 资源 `external_spine`，并可按需配置 `base_operator`/`base_token` 作为立绘回退），并追加写入 `BattlePlayerData.characters[]`（与原版干员共存；`skills: []` + `selected_skill_slot: 0` 原生置 `mainSkill = null`）。

| 技能形态 | 官方 `BasicSkill` 子类（`Torappu.Battle`） | 配套官方 `Ability` / `Behaviour` 组件 | 关键语义 |
|---|---|---|---|
| **常规持续 / 瞬发技能** | `CastSkill` | `ActiveBuffAbility`、`ActiveAbilityWrapper`、`BuffDuringSkill`、`BuffAfterSkill`；覆盖范围/攻击时走 `UnitMode[1]` + `Nodes.SwitchMode` | `duration > 0` 为持续技，`duration == 0` 为瞬发技；`BuffDuringSkill` 随技能启停，`BuffAfterSkill` 在结束时触发 |
| **弹药制技能** | `CastSkillWithLimitTimes` | 静态挂载于 `Mode[1]` `_attack` 的 `AbilityEventCounter`（`_modeIndex = 1`、`_attackBlackboardModeIndex = 1`、`attack@trigger_time`，对齐 `skchr_wisdel_3`）+ `Nodes.SwitchMode` + `SkillDurationType.AMMO (1)` | 原版弹药条与攻击事件计数，耗尽自动结束；省略 `duration` 默认 `-1.0` |
| **可手动关闭持续技** | `CastSkillWithSuspendable` | `ActiveBuffAbility`、`ActiveAbilityWrapper`、`BuffDuringSkill`；覆盖范围/攻击时走 `UnitMode[1]` + `Nodes.SwitchMode` | 持续期内允许玩家主动关闭（开启期间 `BasicSkill.isAffecting == true` 且 `op_triggerable == true`） |
| **永续开关切换技** | `ToggleSkill` | `ActiveBuffAbility`、`ActiveAbilityWrapper`、`BuffDuringSkill`；覆盖范围/攻击时走 `UnitMode[1]` + `ToggleSkill._switchToMode = 1` | `duration: 0.0`，随时手动开/关，原生切换模式、范围与 Buff |
| **强力击 / 替换普攻 / 连击** | spec 写 `"ReplacementSkill"`，运行时装配 `Torappu.Battle.ReplacementSkillFixed` | `MeleeAttack` / `MultiMeleeAttack` / `RangedAttack` / `MultiRangedAttack`（`Torappu.Battle.Abilities`） | 满技力自动替换下一次普攻（`skill_type: "AUTO"` + `SpType.INCREASE_WHEN_ATTACK`） |
| **纯被动技能** | `PassiveSkill` | `PassiveBuffAbility`（`Torappu.Battle.Abilities`） | `skill_type: "PASSIVE"`、`SpType.NONE (0)`，部署即生效 |
| **范围 / 自定义范围 / 全图光环** | 挂于天赋或技能 `Ability` | `ALLY` 宿主攻击范围用 `CharacterNonPhysicsAuraAbility`；自定义 `aura.range_id` 用 `ConstBoxRange` + `AuraAbilityRealCheck`；`ENEMY`/`BOTH`/`ALL` 攻击范围用 `GlobalAuraAbility` + `InAttackRangeTargetValidator`（`_forceTick=true`）；全图光环用 `GlobalAuraAbility` | 支持 `TargetOptions`/`TargetValidator`、`self_option`、`listen_unit_reborn_event`、`_buffs` 与纯 `effects` 视觉光环 |

**关键字段与装配细节**：
- **多技能（`skills[]` + `selected_skill_slot`）**：单份 `ark-custom-manifest-v2` 在 `operators[i].skills[]` 打包全部 1~3 个技能，每项包含 `slot`、`skill_type`、`sp`（含 `increment`，默认 `1.0`）、独立 `range`/`range_id` 与 `attack_override`，以及 9 项原版 `BasicSkill` 字段（`allow_no_target`、`is_overload_skill`、`play_skill_begin_anim`、`switch_to_state`、`check_finished_buff_when_stop_affect`、`recover_sp_if_target_dead`、`cancel_if_search_target_failed`、`restart_fsm_on_end`、`skill_level`）。弹药技能须显式设 `skill_class: "CastSkillWithLimitTimes"` 与 `ammo_count > 0`。
- **干员与攻击配置**：`chassis` 暴露 `sub_profession_id` 及 7 项原版 `Character` 字段（`occupy_deploy_cnt`、`need_specify_direction`、`exclude_occupied_by_walk_enemy`、`withdraw_cost_recover_ratio`、`max_withdraw_cost_ratio_of_raw_cost`、`motion_mode`、`block_mode`）；`AttackProfileSpec` 暴露 `limit_target_num`（`false` = 无限目标真群攻）、`use_blocked_selector`、`keep_target`、`atk_scale_key`、`disable_combat_attack`、`combat_attack`（`RangedAttack`/`RangedHeal` 必填 `projectile_key`，`max_targets_by_block=true` 与 `max_targets` 互斥）；`stats` 默认 `magic_resistance=0.0, cost=18, block_cnt=2`，支持 5 项布尔免疫（对应免疫 Buff 原生设 `is_durable_buff=true, status_resistable="NO"`）。
- **递归 `ActionNode` / `ActionNode[]`**：支持嵌套声明控制流子节点（`kind: "action_node"` / `"action_node_array"`），可直接编写 `Nodes.IfElse`（`_conditionNode` / `_succeedNodes` / `_failNodes`）、`Nodes.IfConditions`（`_conditionsNode` / `_succeedNodes` / `_failNodes` / `_isAnd`）、`Nodes.ForEachTargetInRange`（`_perTargetActions`）、`Nodes.RandomAction`（`_probKey` / `_actions` / `_otherwiseActions`）。
- **2.8.01 C# 命名空间速查（核对 `dump.cs`）**：
  - `Torappu.Battle`：`BasicSkill`、`CastSkill`、`CastSkillWithLimitTimes`、`CastSkillWithSuspendable`、`ToggleSkill`、`ReplacementSkillFixed`、`PassiveSkill`；
  - `Torappu.Battle.Skills`：`BuffDuringSkill`、`BuffAfterSkill`；
  - `Torappu.Battle.Abilities`：`ActiveBuffAbility`、`ActiveAbilityWrapper`、`PassiveBuffAbility`、`CharacterNonPhysicsAuraAbility`、`AuraAbilityRealCheck`、`GlobalAuraAbility`、`AbilityEventCounter`、`MeleeAttack`、`MultiMeleeAttack`、`RangedAttack`、`MultiRangedAttack`、`Heal`、`RangedHeal`、`EmptyAbility`。

### 2.2 完整 39 字段 `BuffData` 与表现字段

`Torappu.Battle.BuffData` 的全部 39 个官方字段均以 1:1 对应的规范 **snake_case** 字段名暴露在 `UnitSpec` / `CustomEnemySpec` / `ark-custom-manifest-v2` 中：

1. **生存期与定时触发**：`life_time_type`、`life_time`、`duration_key`、`remaining_time_key`、`take_snapshot_when_extend`、`trigger_life_type`（配置 `trigger_interval > 0` 时设为 `INFINITY = 2`）、`trigger_cnt`、`trigger_interval`、`wait_first_trigger_interval`、`first_trigger_interval`。
2. **覆盖仲裁与叠层**：`disable_override`、`override_key`、`override_type`、`max_stack_cnt`（`-1` 为无限叠层）、`max_valid_stack_cnt`、`refresh_remaining_time_when_stack_max`、`clear_all_stack_cnt_when_time_up`、`independent_character_source`、`priority`、`priority_bb_keys`。
3. **控制响应、模板与黑板**：`buff_key`、`load_from_db`、`template_key`、`attr_modifiers`（`attribute_type`、`formula_item`、`value`、`load_from_blackboard`、`fetch_base_value_from_source_entity`）、`abnormal_flags` / `abnormal_combos` / `abnormal_immunes`、`is_durable_buff`、`is_damage_missable`、`is_silenceable`、`is_stunnable`、`is_freezable`、`is_levitatable`、`is_ground_boundable`、`status_resistable`、`override_on_event_priority`、`on_event_priority`、`strip_blackboard_params_with_buff_key`、`blackboard`、`enable_init_direction_from_source`。
4. **视觉、音效与 UI**：Buff 级 `override_effect_key`、`audio_signal`、`effect_key`；动作/技能级 `begin_effects`、`projectile_key`；干员/技能级 `name`、`trait_description`、`talents[].{name, description}`、`skill.{name, description, icon_id}`。

> **2.8.01 `Buff.Reset` 注意点**：`LIMITED` Buff 的 `duration_key` 留空时会默认读取黑板键 `"duration"`；若子 Buff 由技能派生，可能继承 `SkillData.blackboard["duration"]`。需要独立固定时长时，请显式指定 `duration_key` 或在子 Buff 自身 `blackboard` 中写入 `"duration"`。

### 2.3 2.8.01 引擎枚举速查（核对 `dump.cs`）

| 枚举类 | 底层类型 | 精确枚举值 |
|---|---|---|
| `Torappu.SkillType` | `int32` | `PASSIVE = 0`, `MANUAL = 1`, `AUTO = 2` |
| `Torappu.SkillDurationType` | `int32` | `NONE = 0`, `AMMO = 1` |
| `Torappu.SpType` | `int32` | `NONE = 0`, `INCREASE_WITH_TIME = 1`, `INCREASE_WHEN_ATTACK = 2`, `INCREASE_WHEN_TAKEN_DAMAGE = 4`, `ATTACK_OR_DAMAGE = 6`, `ALL = 7`, `NEVER_USE = 8`（spec 写 `"PASSIVE"`） |
| `Torappu.LifeType` | `byte` | `IMMEDIATELY = 0`, `LIMITED = 1`, `INFINITY = 2`, `CUSTOM = 3` |
| `BuffData.OverrideType` | `int32` | `DEFAULT = 0`, `STACK = 1`, `UNIQUE = 2`, `EXTEND = 3`, `EXTEND_TIME = 4` |
| `BuffData.StatusResistable` | `byte` | `NO = 0`, `YES = 1`, `AUTOMATIC = 2` |
| `Torappu.Battle.DamageType` | `int32` | `NONE = 0`, `PHYSICAL = 1`, `MAGICAL = 2`, `PURE = 3`, `HEAL = 4`, `ELEMENT = 5` |
| `Torappu.Battle.ElementType` | `int32` | `NONE = 0`, `SANITY = 1`, `WATER = 2`, `FIRE = 3`, `DARK = 4`, `ANGER = 5` |

### 2.4 攻击范围、反隐匿、自然回血、装置/召唤物与资产预加载

- **攻击范围（`RangeDB`）**：支持 `{"mode": "preset", "range_id": "3-1"}` 或自定义网格 `{"mode": "grid", "grids": [[-1,2], [0,2], ...]}`（朝向 `RIGHT` 的 `[row_offset, col_offset]`），由引擎注册进 `RangeDB`。
- **反隐匿与索敌**：
  - 敌方隐匿使用 `AbnormalFlag.INVISIBLE (9)`，友方迷彩使用 `AbnormalFlag.CAMOUFLAGE (17)`。
  - 反隐匿在 `AttackProfileSpec`、`AuraSpec` 与 `Nodes.AOEDamage` 中统一通过 `target_options` 声明（`enable_advanced_options: true`、`ignore_target_free: true`、`only_ignore_some_of_target_free_case: true`、`abnormal_flag: "INVISIBLE"`）。
  - `AttackProfileSpec.ignore_camouflage` 1:1 映射 `AdvancedSelector._forceIgnoreCamouflage`；打阻挡数目标用 `max_targets_by_block: true`；无限目标群攻用 `limit_target_num: false`。
- **自然生命回复 vs 治疗**：每秒回血使用 `AttributeType.HP_RECOVERY_PER_SEC`（`"formula_item": "ADDITION"`），走原生 `Entity._UpdateHpRecovery`（可回绝食干员且不触发受治疗事件）。
- **召唤物（`tokens[]`）与装置（`traps[]`）**：
  - 均显式声明原版字段：`root_class`、`profession`、`position`、`entity_category`、`occupy_deploy_cnt`、`exclude_occupied_by_walk_enemy`、`need_specify_direction`、`initial_cnt`、`max_deploy_cnt`、`max_deck_stack_cnt`、`token_or_host_key`、`recharge_only_once`、`on_born_buff_keys`、`is_infinity`、`withdrawable`、`side_type`、`hit_range_id`。
  - 默认值：`TokenSpec` 默认 `Token / TOKEN / ALL / DEFAULT / occupy=true / initial_cnt=1 / max_deploy_cnt=1`；`TrapSpec` 默认 `Trap / TRAP / MELEE / TRAP_OR_ITEM / occupy=false / exclude_walk_enemy=true / need_dir=false`（干员附属地雷如艾拉陷阱需显式设 `profession: "TOKEN"`）。
  - 持卡与宿主生命周期：开局即持卡直接设 `initial_cnt > 0`（宿主上场解锁）；需在宿主部署时补卡，则在宿主天赋 Buff `ON_BUFF_START` 使用官方 `Nodes.RechargeTokenByKey`（2.8.01 `Execute` 固定读取黑板键 `"cnt"` 而忽略 `_cntKey`，请在黑板中写 `"cnt": N`），配合 `Token._rechargeOnlyOnce` 控制单次或每次再部署补给；宿主退场清理召唤物使用官方 `Nodes.KillTokens` / `Nodes.WithdrawTokens`。
  - 自定义同格叠放 / 部署策略在 QuickJS 中通过 `ark.on("checkBuildable", (ev) => { ... ev.allow = true; ev.overlap = true; })` 实现。
- **资产预加载（`preload`）、外置裸 Spine（`external_spine`）与外置 AssetBundle（`external_assets`）**：
  - 编译器自动聚合所有特效、弹道、敌人、外观键写入顶层 `preload: {effects, projectiles, enemies, skins}`，C++ 经 `ResourceCollector` + `ResourceRouter.GetEnemyPath` 预加载；
  - 外置裸 Spine 3.8 在 `chassis.external_spine` / `tokens[].external_spine` 中声明 `{skeleton_file (.skel/.json), atlas_file (.atlas.txt), textures ([.png]), scale, graphic_scale, graphic_offset, default_face, muzzle_pos, hit_pos, head_pos, straight_alpha, animations, mix_settings}`，路径相对 manifest 所在目录解析，C++ 运行时直接通过 Unity `ImageConversion.LoadImage` + Spine-Unity 3.8 `SpineAtlasAsset` / `SkeletonDataAsset` / `SkeletonAnimation` + 原生 `SingleSpineAnimator` / `FaceSwitcher` 与战斗 Shader `Torappu/Spine/Skeleton-AlphaSplit (Z-Distorted)` 装配；无原创美术需测试效果时，可使用离线工具脚本 `ark-battle/tools/export_vanilla_assets.py spine <unit_id> --out <dir> --name <stem>` 导出测试素材到干员包目录；
  - 外置自定义 AB 使用扁平映射 `external_assets: {"<logical_path>": "<bundle_path>" | {"bundle_path": "<ab_path>", "asset_name": "<optional_name>"}}`（相对路径同样相对 manifest 所在目录解析），经 Unity `AssetBundle.LoadFromFile` 加载。

### 2.5 自定义关卡机制（`CustomStageSystem` / `stage_mechanics`）
- **声明式配置（`stage_mechanics`）**：
  - `zones[]`：固定格集合或 `center+radius/offsets`，支持入区自动挂/卸 `zone_buffs`（支持显式 `source_uid`/`sourceUid`、按 `(uid, buff_key)` 独立引用计数处理重叠区、`STACK` 叠层 Buff 按 `dec_stack=true` 单层退栈）与激活/失活自动 `tile_rewrite`/`RestoreOptions`（多区重叠同格时卸载区按剩余激活区顺序重放改写）。
  - `links[]`：有向 `A -> B` 或双向 `A <-> B` 空间拓扑图，支持多对并发与扇出/扇入。
  - `meters[]`：全局关卡槽，支持双向阈值跨越（`direction: "up" | "down" | ""`）、`max_reached` 在 `auto_reset_on_max` 清零前触发，以及显式 `reset_on_active_end`/`resetOnActiveEnd`（默认 `false`）。
- **事件驱动脚本接口**：配合 `ark.stageCreateZone` / `ark.stageLinkZones` / `ark.stageSchedule`（30Hz 确定性延时队列，支持 `groupKey` 取消）/ `ark.stageRunTagged`（同步防递归标签）与离散事件 `stageTimer`、`stageZoneEnter`/`Exit`、`stageLinkBroken`、`stageMeterChange`；引擎在 `custom_snapshot.stage`（`schema_version: 1`）输出纯数据快照供 Windows 渲染消费。
- **跨阵营召唤物注意**：如白铁 S3 铁钳号（`token_10027_ironmn_pile3`）物理上为 `side === SideType.ENEMY (2)` 且位于 `UnitManager.enemies` 桶中；目标过滤应结合 `isEnemy`、`isToken`/`isTrap`、`category`、`isTargetFree`、`isHealFree`、`isInvincible` 综合判断。

---

## 3. QuickJS-NG 零 `tick` 规范与透明原语约定

> **三层 `tick` 告警门禁**：`script_ast.py` 静态编译期、[ark-engine.d.ts](../../../ark-battle/native/ark-engine.d.ts) JSDoc、以及 `script_engine.cpp` 运行期都会对注册 `ark.on("tick", ...)` 发出告警（并在 `tick` 内调用伤害/生命周期或轮询实体列表 API 时给出反模式警告）。

### 常见误区 vs 正确原生写法

| 误区 | 原因 | 正确写法 |
|---|---|---|
| 在 `tick` 里 `listTraps()` + `listEnemies()` 算距离并手动 `dealRawDamage` 模拟引爆 | 绕开原生触发器、眩晕/无敌规则且 30Hz 轮询开销高 | `spec.traps[]` 配置原生陷阱与 `TargetTrigger` 触发 |
| 在 `tick` 里按 `frame % 30 === 0` 调 `dealRawDamage` 模拟普攻或周期技能 | 脱离攻速、范围、阻挡与控制状态 | 用原生 `BasicSkill` + `Attack` 组件或 `BuffData.trigger_interval` |
| 在 `tick` 里手算弹道位移、追击位移或帧倒计时队列 | 30Hz 跨 C++/JS 开销高且易漂移 | 离散事件调用 C++ 热路径控制器 `ark.setProjectileTrajectory` / `ark.setUnitPursuit` 或 `ark.stageSchedule` + `stageTimer` |
| 用 `beforeApplyModifier` 模拟打断攻击/治疗出手 | 拦不住已生成弹道、弹药消耗和攻回技力 | 取消出手使用 `ark.on("abilityCastStart", ctx => ctx.cancel(ark.AbilityFinishReason.PALSY, false))`（按需检查 `ctx.spellCnt === 0` 及 `familyGroup`）；`beforeApplyModifier` 用于伤害/治疗数值改写、抵消或重定向 |
| 在 `characterBorn` 内同步调用 `clearRawCostOverride()` | `BuildCharacter` 在 `OnBorn` 之后才扣费，会导致误扣原价 | 延后至后续事件（如 `buffFinish` 或下次切换）再清理 |

### 编写 QuickJS 脚本的 4 条要点
1. **确定性**：禁止 `Math.random()`、`Date.now()`、`new Date()`、`performance.now()`；概率判定统一用 `ark.dice(prob)` / `ark.random()`。
2. **AB 预加载声明**：脚本中 `spawnToken` / `spawnEnemy` / `spawnStaticProjectile` / `spawnEffect` 用到的官方键须声明在 `spec.extra_tokens` / `spec.extra_enemies` / `spec.extra_projectiles` / `spec.extra_effects`。
3. **透明原语选项**：
   - 路径单位：`ark.spawnEnemy(enemyKey, waypoints, opts)`（生成友方护卫时显式传 `{ side: ark.SideType.ALLY, blockSide: ark.SideType.ENEMY, canNotExit: true, countInTotal: false, harmful: false, logInStats: false }`）。
   - 弹道轨迹：`ark.setProjectileTrajectory(proj, spec)` 中 `dealDamage` 默认 `false`（仅触发 `projectileCustomHit(proj, target, 0)`）；需 C++ 自动结算伤害时显式传 `dealDamage: true` 与 `targetSide` / `motionMask` / `respectTargetFree` / `respectInvincible` / `applyWay` / `attackType`。弹道空间捕获优先在规格中声明原生 `projectile_auras[]`（`ProjectileAuraAbility` + `CircleRange` / `ConstBoxRange` + `ProjectileValidator` + 可选原版 `ProjectileAuraBehaviour`），脚本仅监听透明事件 `projectileAuraEnter(proj, owner, auraId)` / `projectileAuraExit`。
   - 单位追击：`ark.setUnitPursuit(uid, spec)` 支持 `onTargetLost: "hold" | "route"`、`respectPassable`、`respectTargetFree`、`respectTaunt` 与 `mode: "lowest_hp_ratio_ally"`。
   - 其它原语：`ark.spawnToken(key, host, row, col, dir, opts)`、`ark.spawnEffect(effectKey, targetOrPos, opts?)`、`ark.playAnim(entity, animKey, opts?)`、`ark.replaceAnim(entity, pairs, overwrite?)`、`ark.addBuff`（黑板支持 `number | string | boolean`）、`ark.removeBuff(uid, key, decStack?, decCnt?)`、`ark.getTileUnits(row, col, opts?)`（默认返回干员与敌人）、`ark.setHp(uid, hp, opts?)`（支持 `direct: false` 走 `SetHpInternal`）。
4. **单源 `.js`、严格类型检查与蓝图校验**：外部脚本优先用 `spec.script_file` 引用；必须通过 `validate_and_compile_unit` / `validate_and_compile_enemy`（`tsc --strict` + linter，目标 0 errors, 0 warnings）与 `arkbp.py verify <unit_id>`。

---

## 4. Standard 5-Step Workflow

### Step 1 — Decompose & Ground Against Official 2.8.01 Blueprints
1. 拆分基础属性、原生技能装配方案、官方 `BuffDB` 键（[buff-keys-reference.md](../../../docs/mechanics/status/buff-keys-reference.md)）与官方 `ActionNode`（`search_action_nodes` / `get_action_node_schema`）。
2. 参考最接近的官方 2.8.01 蓝图（`search_official_units` + `inspect_official_blueprint`），核对特效、音效与图标键。
3. 确认是否可 100% 声明式原生实现；能原生实现则不写 `script`。

### Step 2 — Author Declarative Spec (避开常见方舟公式陷阱)
1. **4 乘区属性修饰（`attr_modifiers`）**：
   - `ATK +120%` → `{"attribute_type": "ATK", "formula_item": "MULTIPLIER", "value": 1.2}`；
   - `ASPD +60` → `{"attribute_type": "ATTACK_SPEED", "formula_item": "ADDITION", "value": 60}`。
2. **防御前倍率 vs 防御后增伤**：
   - `ATK × 2.0 - DEF` → `ON_CALCULATE_DAMAGE` 用 `Nodes.AtkScaleUp`（`atk_scale_up` 宏）；
   - `(ATK - DEF) × 1.2` → `ON_OUTPUT_DAMAGE` 用 `Nodes.DamageScale`（`damage_scale` 宏）。
3. **`ON_AFTER_OUTPUT_DAMAGE` 目标与防递归**：
   - 自身 Buff 的 `ON_AFTER_OUTPUT_DAMAGE` 中，`TARGET` 是干员自己，受击敌人是 `MODIFIER_TARGET`；
   - 附加伤害务必设 `skip_modifier_event: true` 或前置 `Nodes.FilterDamageModifer`（`attack_type: "NORMAL"`）。
4. **元素损伤与控制状态**：5 种原版元素用 `ElementType`；第 6 种及以上新元素走声明式 `custom_elements[]`（详见 `ark-custom-element` skill）；原版控制/增减益直接引用第 1 节官方 `BuffDB` 键。
5. **完整性与验收**：填全 UI/VFX/Audio 字段，并在 `acceptance_criteria` 中定义量化断言。

### Step 3 — Static Validation & Compilation (0 Errors, 0 Warnings)
- 调用 `validate_and_compile_unit(spec)` / `upsert_unit_spec(spec)`，消除全部 `errors` 与 `warnings`。
- 运行静态门禁：
  ```bash
  ark-battle/.venv/bin/python ark-battle/examples/verify_best_practices.py
  ```

### Step 4 — Targeted 30Hz Dynamic Verification (`run_unit_trial`)
- 通过独立引擎读数（`s.state()` + `BattleTracer`）验证 `load_ok == true`、`runtime_errors == []`、`stats_idle` / `stats_skill`、`combat_metrics` 与 `acceptance_results`；
- 复杂交互或脚本机制验证 `w1 fast` vs `w2 realtime` 零 diff。

### Step 5 — Publish Blueprint & Export Windows-Portable Bundle
- `publish_unit_to_blueprint(unit_id)`（确认 `arkbp.py verify <unit_id>` 返回 `0`）；
- `export_portable_bundle(unit_id)` 导出单份纯数据 `<unit_id>.manifest.json`，并将单位的 `external_spine` 裸文件与 `external_assets` `.ab` 自动打包至 `<export_dir>/assets/` 且改写为相对路径，Linux 与 Windows 开箱即用。

---

## 5. Custom Enemies & Multi-Phase Bosses (`EnemySpec`)

同一套 Pure-C++20 `ark-custom-manifest-v2` 引擎原生支持自定义敌人与多阶段 Boss：
- **原生 `EnemyDB.TryGet` 拦截与独立标志**：兼容 `LevelData.waves` 与 `BattleController.CreateEnemy`，与自定义干员共存于同一份 manifest。非敌对移动单位使用 `chassis.side_type_index: "ALLY" | "ENEMY" | "NEUTRAL"`、`specific_block_mask` 及互相独立的原版标志 `can_not_exit`、`not_count_in_total`、`mark_unharmful`、`dont_log_in_stats`；`EnemyStatsSpec` 的 5 项异常免疫默认均为 `False`，按需显式声明。
- **首选纯原生声明式（0 QuickJS）**：使用 39 字段 `BuffData`（`trigger_interval` + `trigger_life_type = INFINITY` 实现周期技能/光环）+ 递归 `ActionNode` + 官方 `BuffDB` 键 + 原生 `Entity.m_es` 护盾。
- **事件驱动 QuickJS-NG（零 `tick`）**：同样支持 `tokens`、`extra_tokens`、`extra_projectiles` 与 `script`；周期定时使用原生 `trigger_interval` + `Nodes.LuaNode(_luaActionName: "ark.js.*")` 或 `ark.stageSchedule` + `stageTimer`。

---

## 6. Tool Invocation Reference (MCP & CLI Equivalence)

| Category | MCP Tool | CLI Equivalent (`ark-battle/bin/ark-battle ...`) |
|---|---|---|
| 目录与查询 | `list_chassis_and_carriers` / `search_official_units` / `inspect_official_blueprint` | `unit chassis` / `unit search-official "<q>"` / `unit inspect-official <id>` |
| 原语与节点 | `list_macro_primitives` / `search_action_nodes` / `get_action_node_schema` | `unit macros` / `unit search-nodes "<q>"` / `unit node-schema <Node>` |
| 干员编管 | `list_custom_units` / `get_unit_spec` / `clone_official_unit` | `unit list` / `unit show <id>` / `unit clone <base> <new_id>` |
| 编译与保存 | `validate_and_compile_unit` / `upsert_unit_spec` | `unit validate <spec.json>` / `unit upsert <spec.json>` |
| 试炼与导出 | `run_unit_trial` / `export_portable_bundle` / `publish_unit_to_blueprint` | `unit trial <id> --scenario <name> --slot w1` / `unit export <id>` / `unit publish-blueprint <id>` |
| 敌人与 Boss | `list_enemy_chassis_and_primitives` / `validate_and_compile_enemy` / `upsert_enemy_spec` / `run_enemy_trial` / `export_portable_enemy_bundle` / `publish_enemy_blueprint` | `enemy chassis` / `enemy validate <spec.json>` / `enemy upsert <spec.json>` / `enemy trial <id> --slot w1` / `enemy export <id>` / `enemy publish-blueprint <id>` |

## 7. Safety & Resource Rules
- 始终传入 `--slot w1`（并发时用 `w2`..`w5`）保持 Wine 前缀与运行时隔离。
- 不向 `/tmp` 写临时文件（内存盘）。
- 保持官方客户端目录（`ARKSTUDIO_CLIENT_DIR`）严格只读。
- 验证结束后确认 `pgrep -af "ArkStudioPlayer|wineserver|Xvfb"` 无残留进程。
