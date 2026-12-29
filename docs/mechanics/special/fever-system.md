# Fever 机制

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [月光](./moonlight.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [技能生命周期与 Behaviour](../unit/skill/lifecycle-and-subclasses.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

**Fever 机制**（底层核心类 `FeverSystemManager`，环境键 `env_033_fever` / 玩法前缀 `ba.fever`）是 Ave Mujica 联动角色的全局能量共享与狂热爆发系统。该管理器继承自 `GlobalEnvSystem.EnvManager`（基类 `GlobalEnvSystem.Behaviour` 持有 `system` 于 `0x18` 与 `m_map` 于 `0x20`，`EnvManager` 持有 `_metadata` 于 `0x28`），在状态变化时通过 `GlobalEnvSystem.OnEnvChanged` / `OnEnvEvent` 向 `EnvFeverDuckingMusic` 等环境执行器广播，协同干员技能行为与战斗 HUD 共同运转。

![Fever 机制：充能激活、狂热倒计时与阶梯广播](../diagrams/special-fever-system.svg)

---

## 1. 系统定位与归属区分

`FeverSystemManager` 读取全局静态表 `GameDataConsts.FeverGameData`（位于 `GameDataConsts + 0x2D0`）中的两项核心参数：`feverDuration`（狂热持续总时长）与 `feverNeed`（蓄满激活狂热所需能量上限）。

需要注意，SideStory「揭幕者们」关卡中的烟花发射器、引线与狂欢机制在客户端由独立的 **`Act38SideBattleManager`** 控制，与 `FeverSystemManager` 属于两套完全不同的系统。

---

## 2. 积攒、激活门控与狂热倒计时

1. **能量积攒（`AddFeverIfNotFull`）**：
   - 由技能动作节点 `Nodes.AddFeverBySourceIfNotFull` 调用；在尚未进入狂热且未蓄满时向 `m_data.feverCollected` 累加能量，上限钳制至 `gameData.feverNeed`。

2. **狂热激活四道门控（`TryActiveFever`）**：
   - 由 `Nodes.TryActiveFeverIfFull` 在能量蓄满（`isFeverFull`）时触发，依次校验 4 项条件，任一不满足即返回：
     1. `!m_data.inFever`（不可重复激活）；
     2. `!globalEnvSystem.isGlobalDisabled`（全局环境系统未被禁用）；
     3. 触发源 `entity` 可强转为 `Character`，且其 `skill != null && skill.owner != null`；
     4. `m_data.feverCollected >= gameData.feverNeed`。
   - 全部通过后同步执行：置 `m_data.inFever = true`、**直接清零已攒能量 `m_data.feverCollected = 0`**、将剩余时长设为 `m_data.feverRemainingTime = FP(gameData.feverDuration)`、记录触发者 `m_data.feverSourceInstanceId = entity.instanceUid`，并向 `GlobalEnvSystem` 广播 `_feverStartEvent`（同步驱动 `EnvFeverDuckingMusic` 切换战斗音频闪避/高潮轨）。

3. **帧推进与退出清理（`OnTick` & `_DropFever`）**：
   - **`OnTick(FP deltaTime)` 非狂热期无衰减**：调用 `base.OnTick(deltaTime)` 后首项检查即为 **`if (!m_data.inFever) return;`**（随后检查 `isGlobalDisabled`），因此非狂热期间**不存在任何自然能量衰减**，已积攒的 `feverCollected` 会完整保留直至激活。
   - 处于狂热期时，若 `m_data.feverRemainingTime <= 0` 则执行状态退出清理，否则扣减 `m_data.feverRemainingTime -= deltaTime`。
   - **`_DropFever()` 为退出清理函数**：将 `m_data.inFever` 复位为 `false`、`feverRemainingTime` 归 `0`、`feverSourceInstanceId` 归 `0`，并调用 `_UpdateFeverStep()` 刷新阶梯事件状态。

---

## 3. 参战人数阶梯广播与干员侧协同

- **人数阶梯广播与防抖（`_UpdateFeverStep`）**：
  - 干员进出狂热时调用 `MarkJoinFever` / `MarkLeaveFever` 维护字典 `m_feverCharacterSet`（`ListDict<string, int>`），随后进入 `_UpdateFeverStep()`：
    1. 统计 `m_feverCharacterSet` 中计数 `Value > 0` 的参战干员数 `count`；
    2. **防抖跳过**：若 `count == m_data.feverCharacterCount`，直接返回不重复广播；
    3. 顺序遍历 `_feverSteps`（`List<FeverStepSetting>`），跳过所有 `step.feverCharacterCount > count` 的配置项；**一旦命中首个满足 `step.feverCharacterCount <= count` 的条目，立即调用 `GlobalEnvSystem.OnEnvChanged(step.feverStepEvent)` 并跳出循环**（每次人数变更至多广播 1 条最高匹配阶梯事件，因此配置表需按人数阈值降序排列）；
    4. 将 `m_data.feverCharacterCount` 更新为 `count`。
- **干员技能 `FeverBehaviour` 与 HUD 对接**：
  - 干员侧 `FeverBehaviour` 缓存 `FeverSystemManager` 引用（详参 [技能生命周期与 Behaviour](../unit/skill/lifecycle-and-subclasses.md)），监听 `data.inFever` 与 `isFeverFull`，通过 `_JoinFever` / `_JoinFeverDuringSkill` 调用 `MarkJoinFever`，技能结束或退场时经 `_LeaveFever` 调用 `MarkLeaveFever`，期间注入 `AbnormalFlag.SKILL_NOT_ACTIVATABLE (24)` 禁止重复手动开启；
  - `FeverCommonBehaviour` 负责进出狂热时的 Buff 切换（`_buffs` / `_buffAfterFever`）、SP 暂存恢复（`m_spBeforeFever`）及持续施放；
  - 战斗 HUD 中的 `FeverPrepareSlider` 与 `FeverCastSlider` 直接读取 `FeverSystemManager.data` 渲染积攒进度条与狂热倒计时条。

---

## 4. 系统摘要、核心字段偏移与参考源码索引

### 4.1 机制摘要

| 机制与核心类 | 底层架构与驱动方式 | 核心传播 / 结算规则 | 关键边界与解耦下游 |
|---|---|---|---|
| **Fever 机制**<br>`FeverSystemManager` | `GlobalEnvSystem.EnvManager`；节点攒条与激活 + `OnTick` 倒计时 | 蓄满 `feverNeed` 经 4 项门控激活，清零能量并进入 `feverDuration` 狂热期 | 归属 Ave Mujica 联动（非 `Act38SideBattleManager`）；非狂热期无衰减；`_UpdateFeverStep` 防抖且仅广播首个匹配阶梯 |

### 4.2 核心类型字段偏移

基类共享偏移：`GlobalEnvSystem.Behaviour` 持有 `system`（`0x18`）与 `m_map`（`0x20`），`EnvManager` 持有 `_metadata`（`0x28`）。

| 类型 | 偏移 | 字段名与用途说明 |
|---|---:|---|
| `FeverSystemManager` | `0x30..0x48` | `_feverStartEvent`、`_feverCharacterJoinEvent`、`_feverCharacterLeaveEvent`、`_feverSteps (List<FeverStepSetting>)` |
| `FeverSystemManager` | `0x50` / `0x58` | `m_feverCharacterSet (ListDict<string, int>)`、`m_data (FeverStatus)`：参战人数计数表与全局狂热状态载体 |
| `FeverStatus` / `FeverGameData` | `0x10..0x2C` / `0x10..0x14` | `FeverStatus`：`inFever`、`feverRemainingTime`、`feverCollected`、`feverCharacterCount`、`feverSourceInstanceId`；`FeverGameData`：`feverDuration`、`feverNeed` |

### 4.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 模块 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| Fever 能量与狂热循环 | `FeverSystemManager::OnTick` (`0x883D70`)<br>`FeverSystemManager::_DropFever` (`0x884230`)<br>`FeverSystemManager::_UpdateFeverStep` (`0x8842F0`)<br>`FeverSystemManager::TryActiveFever` (`0x883F90`)<br>`FeverSystemManager::AddFeverIfNotFull` (`0x883840`)<br>`FeverSystemManager::get_isFeverFull` (`0x884840`)<br>`FeverSystemManager::MarkJoinFever` (`0x8839B0`)<br>`FeverSystemManager::MarkLeaveFever` (`0x883B80`)<br>`FeverBehaviour::_JoinFever` (`0x9D5C70`)<br>`FeverBehaviour::_JoinFeverDuringSkill` (`0x9D5A50`)<br>`FeverBehaviour::_LeaveFever` (`0x9D5FD0`) | 4 项激活门控、非狂热期无衰减、倒计时归零退出清理、参战人数阶梯防抖广播与干员 `FeverBehaviour` 协同 |
