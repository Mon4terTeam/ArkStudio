# 特殊玩法模式覆写

常规主线与多数活动关卡运行于 `GameModeFactory.DefaultGameMode`。本目录收录其他常驻玩法模式对核心战斗流程的覆写规则。红色虚线链接表示规划中尚未编写的词条。

| 模式 | 对应 `GameMode` | 涵盖范围 |
|---|---|---|
| [集成战略（肉鸽）](../stage/roguelike-pipeline.md) | `RoguelikeGameMode` / `RoguelikeDeifyGameMode` | `RoguelikeBattleManager` 59 个外围处理器映射、藏品/分队叠层与战前注入规则 |
| [生息演算（SandboxV3）](sandbox-v3.md) | `SandboxV3GameMode` / `SandboxV3BuildGameMode` | `SandboxV3BattleStatManager`、设施耐久、资源采集、天气与跨日持久化 |
| [保全派驻（Legion）](legion.md) | `LegionGameMode` | 战术装备叠层继承、牌库循环与费用/撤退覆写 |
| [卫戍协议（AutoChess）](autochess.md) | `AutoChessGameMode` | 客户端仿真与服务端权威边界、三子场景、0.2s 自动部署与 15 类施法、符文/盟约/战中换人、Boss 协同锁步与超时制裁 |
