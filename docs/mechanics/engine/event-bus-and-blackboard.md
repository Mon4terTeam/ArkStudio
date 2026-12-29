# 全局事件总线与全局黑板

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[帧循环与单帧执行顺序](./frame-loop.md) · [战斗加载与战前装配](./battle-loading.md) · [关卡脚本、战中演出与剧情控制](../stage/level-script-and-opera.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [高频 Action.Nodes 动作节点](../status/action-nodes.md)

战斗引擎内部包含数十个相互独立的模块（UI 血条、代理回放状态监控、敌人进点、技能释放、肉鸽/联机/生息等玩法插件）。为了在不造成模块间循环引用的前提下实时同步关键瞬间并共享跨单位状态，引擎底层构建了两套轻量级全局基础设施：**基于 `EventPool` 的全局事件总线（`BattleEventCenter`）**与**分频道隔离的全局键值黑板（`BattleGlobalBlackboard`）**。

---

## 1. `EventPool` 与 `BattleEventCenter` 双池及 `+10000` 偏移隔离

1. **迭代安全事件容器（`EventPoolBase` / `EventPool<TEnum>`）**：内部同时维护常驻订阅表 `eventsMap`（`+0x10`）与一次性订阅表 `onceEventsMap`（`+0x18`）。底层回调集合 `AddOrRemoveSafeCallbackSet` 通过计数器 `ushort m_iterCounter`（`+0x10`）保证遍历安全：当 `Emit` 正在遍历回调集合时，回调内部新发起的注册或注销请求不会直接修改当前集合，而是暂存至 `m_pendingAddOrRemove`（`+0x20`），待本次遍历归零后统一合并应用。
2. **双事件池与 `+10000` 键空间隔离（`BattleEventCenter`）**：
   - `BattleController.m_eventPool`（`+0x60`）承载原生 65 项 `BattleEvent`；`BattleEventCenter` 作为随 `BattleController` 生命周期自动创建与释放的单例托管器（挂载于 [SingletonHost](./battle-loading.md)），内部持有两套事件池：
     - **`m_oriBattleEventPool`（`+0x10`，`EventPool<BattleEvent>`）**：专用于引擎原生 `0`–`64` 标准战斗事件；
     - **`m_eventPool`（`+0x18`，`EventPool<int>`）**：由 **`CommonEvent`** 通道与 **`PluginEvent`** 通道共用。
   - **偏移隔离实现**：`_EmitCommonEvent` 将 32 字节值类型 `ValueBundle` 装箱后直接以原始整型键 `eventNum` 派发至 `m_eventPool`；而 `_EmitPluginEvent` 会先经 `_GetRealPluginEventNum`（无热更覆写时固定计算 **`realEventNum = eventNum + 10000`**）再将装箱后的 `ValueBundle` 派发至同一个 `m_eventPool`，以固定 `+10000` 偏移彻底隔离通用事件号与外挂插件事件号，避免键空间碰撞。

---

## 2. 全量 65 项 `BattleEvent`（`0`–`64`）分组速查表

以下为 `2.8.01` `BattleEvent` 枚举的完整 65 项编目（按 7 大功能域归档，覆盖全部枚举值 `0`–`64`）：

| 归类（数量） | 枚举名（值） | 语义说明 |
|---|---|---|
| **生命周期与状态（7）** | `ON_GAME_READY` (`0`) | 关卡资源与核心对象初始化就绪 |
| | `ON_GAME_PRE_START` (`1`) | 开战前夕（预初始化完成） |
| | `ON_GAME_START` (`2`) | 战斗正式开始 |
| | `ON_GAME_OVER` (`3`) | 战斗结束（胜负结果已决） |
| | `ON_STATE_CHANGED` (`16`) | `BattleController.State` 主状态迁移 |
| | `ON_GAME_GIVE_UP` (`33`) | 玩家主动放弃当前作战 |
| | `ON_BATTLE_CTRL_DISPOSE` (`49`) | `BattleController` 销毁清理 |
| **倍速、暂停与代理（4）** | `ON_PAUSE_TOGGLED` (`17`) | 逻辑暂停状态切换 |
| | `ON_AUTO_REPLAY_TOGGLED` (`18`) | 代理指挥开关状态切换 |
| | `ON_AUTO_REPLAY_FINISHED` (`19`) | 代理作战录制操作播放完毕，待人工接管 |
| | `ON_SPEED_LEVEL_CHANGED` (`20`) | 战斗倍速等级变更（0.2x / 1x / 2x / 4x） |
| **单位生灭与状态（13）** | `ON_UNIT_POST_BORN` (`4`) | 单位出生后置阶段 |
| | `ON_UNIT_BORN` (`5`) | 单位正式出生（触发血条 HUD 挂载等） |
| | `ON_UNIT_FINISH` (`6`) | 单位生命周期结束（退场/销毁前） |
| | `ON_ENEMY_REACHED_EXIT` (`7`) | 敌人进入保护目标点 |
| | `ON_ENEMY_RECYCLED` (`8`) | 敌人对象回收归池 |
| | `ON_BOSS_ENTER` (`9`) | Boss 单位登场 |
| | `ON_CHARACTER_LOCATE` (`11`) | 干员落地定位完成 |
| | `ON_UNIT_SWITCH_SIDE` (`35`) | 单位阵营切换（如中立/友方/敌方转化） |
| | `ON_UNIT_REPLACED` (`36`) | 单位被另一单位替换 |
| | `ON_UNIT_REBORN` (`43`) | 单位复活重生 |
| | `ON_DUMMY_LOCATE` (`45`) | 全模式拖卡预览假人触碰地块且 `UIController.instance != null` 时由 `OnDummyTouchedToTile`（`0x661A30`）派发，携带 `new object[] { character, tile }` |
| | `ON_CHARACTER_DYING` (`58`) | 干员进入濒死状态 |
| | `ON_TRAP_POST_FINISH` (`59`) | 装置生命周期结束后置阶段 |
| **战斗结算与技能（11）** | `ON_BEFORE_APPLYING_MODIFIER` (`12`) | 伤害/治疗修饰器应用前 |
| | `ON_APPLYING_MODIFIER` (`13`) | 伤害/治疗修饰器应用中 |
| | `ON_APPLIED_MODIFIER` (`14`) | 伤害/治疗修饰器应用完成 |
| | `ON_ABILITY_CASTED` (`15`) | 能力施放完成 |
| | `ON_SKILL_CASTED` (`25`) | 干员或单位技能正式施放 |
| | `ON_CHARACTER_ATK_OR_CBT` (`26`) | 干员执行普攻或进入交战 |
| | `ON_LIFE_POINT_CHANGED` (`34`) | 目标生命（LifePoint）数值变化 |
| | `ON_ATTACK_RANGE_UPDATED` (`42`) | 单位攻击范围发生变更 |
| | `ON_AMMO_CONSUME` (`53`) | 弹药类技能消耗弹药 |
| | `ON_CHARACTER_DIR_CHANGE` (`61`) | 干员朝向改变 |
| | `ON_SKILL_BEGIN_BEFORE_START` (`63`) | 技能开启前摇前夕 |
| **波次、调度与路径（6）** | `ON_BLOCK_ANY_ROUTES` (`23`) | 某条寻路路径被完全阻断（触发不可部署提示） |
| | `ON_PREVIEW_CURSOR_SPAWND` (`24`) | 路径预览红线光标生成 |
| | `ON_WAVE_WILL_FINISH` (`37`) | 当前波次即将结束 |
| | `ON_WAVE_WILL_START` (`44`) | 下一波次即将开始 |
| | `ON_BEFORE_LEVEL_ACTION_EXECUTE` (`52`) | 波次动作节点执行前 |
| | `ON_TILE_LISTENER_REMOVED` (`60`) | 地块监听器被移除 |
| **手牌、输入与 UI（13）** | `ON_GIANTBOSS_HUD_USED` (`10`) | 巨型 Boss 专属血条 HUD 启用 |
| | `ON_PREDEFINED_LOCATION_REACHED` (`21`) | 到达预定义 UI 指示锚点 |
| | `ON_DISPLAY_ENEMY_INFO` (`22`) | 弹出新敌人情报提示面板 |
| | `ON_ACTIVATE_INTERNAL_HIDDEN_CARD` (`27`) | 激活隐藏的待部署手牌 |
| | `ON_PLAYER_OPERATION` (`32`) | 玩家执行部署、撤退或开启技能操作 |
| | `ON_SPECIAL_UI_TRIGGER` (`38`) | 特殊机制 UI 触发器 |
| | `ON_DISPLAY_DECK_BUFF_EFFECT` (`40`) | 展示牌组或手牌 Buff 特效 |
| | `ON_DIALOGUE_START` (`41`) | 战中对话开始 |
| | `ON_DECK_CREATED` (`50`) | 玩家待部署区牌组创建完成 |
| | `ON_TILE_CLICKED` (`54`) | 战场格被点击 |
| | `ON_CHAR_MENU_ENTER` (`55`) | 进入干员选中详情菜单 |
| | `ON_CHAR_MENU_EXIT` (`56`) | 退出干员选中详情菜单 |
| | `ON_TILE_HIGHLIGHT_CHANGED` (`57`) | 地块高亮状态变更 |
| **特定玩法与系统（11）** | `ON_RALLYPOINT_REBORN` (`28`) | 集结点/据点复活（保全/生息等） |
| | `ON_RALLYPOINT_DEAD` (`29`) | 集结点/据点被摧毁 |
| | `ON_RALLYPOINTLIKE_SWITCH` (`30`) | 类集结点状态切换 |
| | `ON_SNAP_SHOT` (`31`) | 战斗快照采集事件 |
| | `ON_DISPLAY_LEGION_BLAST_CARD` (`39`) | 展示保全派驻爆破/战术卡牌 |
| | `ON_COOPERATE_LEVEL_UP` (`46`) | 联机协作模式等级提升 |
| | `ON_COOPERATE_PLAYER_LIFE_TO_ZERO` (`47`) | 联机协作玩家目标生命归零 |
| | `ON_COOPERATE_PLAYER_REVIVE` (`48`) | 联机协作玩家复活 |
| | `ON_GAMECITY_SCORE_CHANGE` (`51`) | 积分/街机类模式分数变动 |
| | `ON_ARKDEX_BATTLE_CHANGED` (`62`) | 图鉴/生态战斗状态变化 |
| | `ON_VASE_BREAKER_VASE_SELECTED_TARGET_CHANGED` (`64`) | 砸罐子（VaseBreaker）选定目标变化 |

---

## 3. `BattleGlobalBlackboard` 7 独立频道与技能树桥接

`BattleGlobalBlackboard` 挂载于 `BattleController.m_globalBlackboard`（`+0x238`），是一套面向整局战斗、按玩法与阵营严格分槽的多频道键值黑板，内部仅持有一个定长数组 `Blackboard[] m_blackboards`（`+0x10`，长度 `E_NUM = 7`，全频道联合掩码 `ALL_CHANNEL_MASK = 127`）：

| 频道枚举（索引） | 位掩码（`BlackboardChannelMask`） | 作用域与典型写入方 |
|---|---:|---|
| `CHARACTER` (`0`) | `1`（`1 << 0`） | 干员侧跨个体共享状态与计数 |
| `ENEMY` (`1`) | `2`（`1 << 1`） | 敌方侧全局共享状态与 Boss 阶段标记 |
| `LEVEL` (`2`) | `4`（`1 << 2`） | 关卡级环境机关、全场触发计数与阶段状态 |
| `ROGUELIKE` (`3`) | `8`（`1 << 3`） | 集成战略（肉鸽）模式全局状态 |
| `AUTOCHESS` (`4`) | `16`（`1 << 4`） | 卫戍协议（自走棋）模式全局状态 |
| `COOPERATE` (`5`) | `32`（`1 << 5`） | 联机协作模式全局状态 |
| `SANDBOXV3` (`6`) | `64`（`1 << 6`） | 生息演算 V3 模式全局状态 |

- **越界拦截与懒初始化（`_EnsureChannel` `0x6BBFF0`）**：每次调用 `_EnsureChannel(channel)` 时，先以无符号比较 `if ((uint)channel >= m_blackboards.Length)` 一步拦截负值与 `>= 7` 的非法频道索引并抛出越界异常；对合法频道若槽位为空，则实例化 `new Blackboard()` 写回数组。不仅写入接口会触发 `_EnsureChannel`，**全部只读查询与删除接口**（单频道 `ContainsKey` `0x6BB850`、`TryGetInt`/`TryGetFloat`/`TryGetFP`/`TryGetString`、`GetIntOrDefault`/`GetFloatOrDefault`/`GetFpOrDefault`、`RemoveKey` `0x6BBB70`）在访问前均会调用 `_EnsureChannel(channel)` 分配空 `Blackboard`。此外，多频道掩码重载 `ContainsKey(BlackboardChannelMask, string)`（`0x6BB780`）固定遍历 `i = 0..6` 对全部命中掩码的频道按位或聚合且**不短路**，传入 `ALL_CHANNEL_MASK (127)` 会一次性实例化全部 7 个频道的空 `Blackboard`。
- **读写能力、定点数写入降精与技能动作树互通**：支持 `int`、`float`、`FP`（定点数）与 `string` 的 `Assign` / `TryGet*` / `Get*OrDefault`、`RemoveKey`、单频道或位掩码多频道联合 `ContainsKey` 以及整局 `Reset`。底层 `Blackboard.DataPair` 数值槽仅保存 IEEE-754 单精度 `float`：`BattleGlobalBlackboard.Assign(BlackboardChannel, string, FP)`（`0x6BB630`）不调用 `Blackboard.Assign(string, FP)`，而是先调用 `FP.AsFloat()` 将 64 位 Q31.32 定点数降精为单精度 `float` 再转发写入（后续通过 `TryGetFP` / `GetFpOrDefault` 读回时再由 `float` 反向转换）；`Assign(BlackboardChannel, string, int)`（`0x6BB410`）同样隐式转为 `float` 写入，超过 `2^24`（`16,777,216`）的整数会产生精度舍入。在技能与环境系统中，共提供 4 个技能动作/条件节点直接读写该黑板，并辅以环境系统同步入口：
  - `Nodes.AddGlobalBlackboard`：将技能局部黑板键值写入指定频道（支持 `_overwrite` 覆写开关）；
  - `Nodes.RemoveGlobalBlackboard`：从指定频道删除键；
  - `Nodes.AssignGlobalBlackboardToBlackboard`：将指定频道的全局值回填至技能局部黑板；
  - `Nodes.FilterByGlobalBlackboard`：在技能条件分支中按 `CompareType` 校验指定频道键值；
  - `HalfIdleTriggerBuffManager.ActionsToTrigger.SetDataFromGlobalBlackboard`：环境系统按 `_gbbChanel` 同步全局黑板数据触发 `ActionArray`。
- **运行时地图标签复用 `LEVEL (2)` 频道（`SetRuntimeMapTag` / `ContainsMapTag` / `ContainsOneOfMapTag`）**：
  - `BattleController.SetRuntimeMapTag(string mapTag, bool isSet)`（`0x668600`）将 `isSet` 转为有符号增量（`true → +1`、`false → -1`），直接以**原始裸键 `mapTag`** 读写 `BattleGlobalBlackboard` 的 `LEVEL (2)` 频道（键已存在则写回 `cur + delta`，不存在则写入 `delta`）；
  - `BattleController.ContainsMapTag(string mapTag)`（`0x6523C0`）与 `ContainsOneOfMapTag(IList<string> mapTags)`（`0x6524C0`）采用双源短路判定：优先查询 `globalBlackboard.TryGetInt(BlackboardChannel.LEVEL /* 2 */, tag, out val)`，只要存在且 **`val > 0`** 即直接返回 `true`；否则无条件回退调用 `Map.instance.CheckHasTag(tag)`。因此运行期写入 `0` 或负值无法屏蔽静态地图原生的 `MapData.tags`；
  - `SetRuntimeMapTag` 具有两项行为边界：（1）**无 `0` 下界钳制**，对未激活或计数为 `0` 的标签调用 `SetRuntimeMapTag(tag, false)` 会将其写入负值（多次撤销则持续递减），导致后续单次 `SetRuntimeMapTag(tag, true)` 仅回升至 `0` 或仍为负值，在 `val > 0` 判定下不会恢复激活；（2）**无前缀隔离**，与技能或关卡脚本经 `Nodes.AddGlobalBlackboard` 写入 `LEVEL (2)` 频道的同名整型键共享键空间。

---

## 4. 核心字段偏移与参考源码索引

### 4.1 核心类字段偏移

| 类 / 结构体 | 偏移 | 类型、字段名与语义 |
|---|---:|---|
| `BattleController` | `+0x60` | `EventPool<BattleEvent> m_eventPool`（引擎原生 65 项标准事件池） |
| `BattleController` | `+0x238` | `BattleGlobalBlackboard m_globalBlackboard`（7 频道全局黑板） |
| `BattleEventCenter` | `+0x10` / `+0x18` | `EventPool<BattleEvent> m_oriBattleEventPool` / `EventPool<int> m_eventPool` |
| `EventPoolBase` | `+0x10` / `+0x18` | `eventsMap`（常驻订阅表） / `onceEventsMap`（一次性订阅表） |
| `AddOrRemoveSafeCallbackSet` | `+0x10` / `+0x20` | `ushort m_iterCounter`（迭代重入计数） / `m_pendingAddOrRemove`（延迟增删队列） |
| `BattleGlobalBlackboard` | `+0x10` | `Blackboard[] m_blackboards`（定长 7 频道懒加载槽数组） |

### 4.2 参考源码索引

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `BattleEventCenter::_EmitCommonEvent` (`0xF31C20`)<br>`BattleEventCenter::_EmitPluginEvent` (`0xF31D10`)<br>`BattleEventCenter::_GetRealPluginEventNum` (`0xF31F50`) | 双事件池、`ValueBundle` 装箱派发与 `+10000` 插件事件号偏移隔离 |
| §2 | `BattleController::OnDummyTouchedToTile` (`0x661A30`) | 全模式拖卡预览假人触碰地块时派发 `BattleEvent.ON_DUMMY_LOCATE (45)` |
| §3 | `BattleGlobalBlackboard::_EnsureChannel` (`0x6BBFF0`)<br>`BattleGlobalBlackboard::Assign(BlackboardChannel, string, FP)` (`0x6BB630`)<br>`BattleGlobalBlackboard::Assign(BlackboardChannel, string, int)` (`0x6BB410`)<br>`BattleGlobalBlackboard::ContainsKey(BlackboardChannelMask, string)` (`0x6BB780`)<br>`BattleGlobalBlackboard::ContainsKey(BlackboardChannel, string)` (`0x6BB850`)<br>`BattleGlobalBlackboard::RemoveKey` (`0x6BBB70`)<br>`BattleGlobalBlackboard::Reset` (`0x6BBC20`)<br>`BattleController::SetRuntimeMapTag` (`0x668600`)<br>`BattleController::ContainsMapTag` (`0x6523C0`)<br>`BattleController::ContainsOneOfMapTag` (`0x6524C0`) | 7 频道全局黑板无符号越界检查与全读写删入口触发的空黑板分配<br>先调 `FP.AsFloat()` 降精为单精度 `float` 再转发写入<br>将 `int` 隐式转 `float` 写入（超 `2^24` 存在舍入）<br>按位或聚合遍历 `0..6` 不短路（传 `ALL_CHANNEL_MASK` 分配全部 7 个空黑板）<br>单频道存在性查询（先调 `_EnsureChannel`）<br>单频道删键（先调 `_EnsureChannel`）<br>整局黑板重置<br>复用 `LEVEL (2)` 频道裸键存取运行时地图标签引用计数与静态标签回退查询 |
