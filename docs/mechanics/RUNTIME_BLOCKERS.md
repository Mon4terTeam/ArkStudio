# 需运行时 / 服务端确认的阻塞项台账

本文件集中记录所有**静态分析已穷尽边界、必须依赖运行时观测或真实对局抓包才能确认**的关键机制环节。凡登记于此的条目，各 Agent **不得猜测或用 PRTS 文本补全数值**，应明确停下并交由用户安排运行时验证。

---

## 台账格式

| ID | 所属模块 | 问题描述 | 静态已证实边界（含证据） | 缺失环节 / 必须运行时的原因 | 状态 |
|---|---|---|---|---|---|
| `RB-001` | `10`（肉鸽/全局 Buff） | 探索者坍缩、萨卡兹年代、界园岁时、黑流树海气象各等级的具体 Blackboard 数值与隐藏组随机规则 | `RoguelikeDataUtil.GetOutBuffs()` 只读取 `pending[0].content.battle.unKeepBuff`；`roguelike_topic_table` 仅含展示文本与等级，无战斗数值（见 [RogueBattleBuffPipeline.md](assets/legacy_docs/RogueBattleBuffPipeline.md)） | 数值与部分隐藏组决策由服务端在生成 BATTLE pending 时动态下发，客户端静态资产不存在 | `open_runtime` |
| `RB-002` | 全局（跨模块） | 当前线上是否对特定战斗方法动态下发了 xLua Hotfix | 静态可检查客户端内置 394 份明文 Lua 与 C# 类中的 `__Hotfix*` 委托槽位 | 运行时热修可由服务端增量下发并覆写委托指针，离线静态分析无法判断线上实时覆盖状态 | `open_runtime` |
| `RB-003` | `01` / `09`（引擎帧边界） | 暂停（`Time.timeScale = 0`）、拖卡子弹时间（`0.2x`）与 1x/2x/高帧率切换边界下，渲染帧输入落入哪一逻辑帧 `FixedUpdate` 的精确帧边界行为（含手操 vs 代理复现 1 帧漂移） | `GameAssembly.dll` 中全部 C# 逻辑已静态证实：`BattleController.SetPaused`（`0x668310`）通过 `UnityEngine.Time.set_timeScale` 切换 `0f` / `m_originTimeScale`；`FixedUpdate`（`0x65A9D0`）驱动 `OnTick`；`PlayerOperationQueue.Drain` 与 `ReplayController.Tick` 均在 `OnTick` 第 13 步消费（`0x676100`）；对象池/UID 逻辑同样可在 C# 静态闭环 | 依赖 **Unity 引擎原生二进制 `UnityPlayer.dll` 的 C++ `TimeManager` / PlayerLoop**（固定步长累加器在 `timeScale` 切换与 `maximumDeltaTime` 截断时的余数保留规则），以及运行时真实帧率抖动导致渲染帧 UI/EasyTouch 输入与 `FixedUpdate` 触发的先后边界（涉及渲染帧与 `FixedUpdate` 帧轴边界时序） | `open_runtime` |
