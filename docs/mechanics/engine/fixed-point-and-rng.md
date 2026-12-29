# 定点数与随机数

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [帧循环与单帧执行顺序](frame-loop.md) · [属性系统](../combat/attributes.md) · [攻击节拍与 Spine 推进](../unit/attack-rhythm.md)

《明日方舟》核心战斗逻辑采用 Q32.32 定点数（`Torappu.FP`）与双流确定性随机数系统，规避不同硬件与运行环境下的浮点误差与随机状态漂移。本词条说明 Q32.32 定点数结构与算术精度、银行家舍入与 `TSMath`、容差比较 `MathUtil`、确定性/非确定性双 RNG 流与底层算法、加权随机与伪随机分布（PRD），以及完整字段偏移与 RVA 索引。

---

## 1. Q32.32 定点数 `FP` 与 `ObscuredFP`

### 1.1 `FP` 结构与算术精度

`Torappu.FP` 内部仅持有单一实例字段 `public long _serializedValue; // 0x0`，以 64 位有符号整数表示定点数，其中高 32 位为整数部分，低 32 位为小数部分（`FRACTIONAL_PLACES = 32`，`ONE = 2^32 = 4294967296`，`HALF = 2^31 = 2147483648`）。

- **定点数乘法（`FP.op_Multiply` / `FastMul`）**：计算 128 位精确乘积后直接向 $-\infty$ 截断右移 32 位，**不执行 `+0.5 ULP` 舍入**：
  ```c
  xl * yh + (((uint64)xl * yl) >> 32) + xh * (yl + (yh << 32))
  ```
- **定点数除法（`FP.op_Division`）**：计算 33 位商后执行 `(quotient + 1) >> 1`（**第 33 位小数四舍五入远离零**），结果溢出时饱和至 `FP.MaxValue` / `FP.MinValue`；**除零时返回 `FP(-1)`（raw `0xFFFFFFFF00000000`），不抛出异常**。
- **配置表 `float -> FP` 转换精度误差**：`Blackboard.GetFP` 与 `FP.op_Implicit(float)` 读取 IEEE-754 单精度 `float` 后，直接按 `(__int64)(float)(val * 4294967296.0f)` 转换（先在单精度浮点内乘以 $2^{32}$ 再截断转 64 位整数）。这使部分十进制小数进入定点数管线时产生微小偏差（例如 `0.6`、`0.05` 略大，`0.04`、`0.01` 略小）。

### 1.2 `ObscuredFP` 反作弊混淆封装

`Torappu.ObscuredFP` 持有 `private ObscuredLong _serializedValue; // 0x0`，用于对敏感战斗定点数提供加密存储与透明算术/比较接口（支持动态重置密钥 `SetNewCryptoKey` 与隐式/显式解包为 `FP`、`float`、`int`）。

---

## 2. 舍入规则、`TSMath` 与容差比较

### 2.1 银行家舍入、向上/向下取整与 `TSMath`

- **`FP.Round` 与 `MathUtil.RoundToInt`**：采用**银行家舍入（四舍六入五成双 / Round-Half-To-Even）**，`MathUtil.RoundToInt(FP)` 直接调用 `FP.Round(a).AsInt()`：
  ```c
  uint32_t frac = (uint32_t)raw;
  int64_t  floorPart = raw & 0xFFFFFFFF00000000LL; // 补码向下取整
  if (frac < 0x80000000U || (frac <= 0x80000000U && (floorPart & 0x100000000LL) == 0))
      return floorPart;                            // 小数 < 0.5，或 == 0.5 且整数部分为偶数
  return floorPart + 0x100000000LL;                // 否则向 +∞ 进 1（使整数部分成偶）
  ```
  负数同样严格遵循补码对称规则：例如 `-0.5`（`floorPart = -1` 奇数）舍入为 `0`；`-1.5`（`floorPart = -2` 偶数）舍入为 `-2`。
- **`FP.Floor` 与 `FP.Ceiling`**：
  - `FP.Floor` = `raw & 0xFFFFFFFF00000000LL`（向 $-\infty$ 截断）；`MathUtil.FloorToInt` 调用 `FP.Floor(a).AsInt()`。
  - `FP.Ceiling` = `(uint32)raw != 0 ? (raw & 0xFFFFFFFF00000000LL) + FP.One : raw`（向 $+\infty$ 进位）；`MathUtil.CeilToInt` 调用 `FP.Ceiling(a).AsInt()`。
- **`TSMath.Ceiling` 无操作透传**：`TSMath.Ceiling` 函数体实际仅有一条 `return a1;`（与 `FP.FromRaw` 折叠为同一地址），**不做任何向上取整**；战斗内所有向上取整均通过 `FP.Ceiling` 或 `MathUtil.CeilToInt` 完成。
- **`TSMath` 数学库**：除 `Floor` / `Round` / `Sqrt` / `Clamp` / `Max` / `Min` / `Lerp` / `SmoothStep` / `Barycentric` / `CatmullRom` / `Hermite` 与 `Absolute(ref TSMatrix, out TSMatrix)` 外，三角与反三角函数（`Sin` / `Cos` / `Tan` / `Asin` / `Acos` / `Atan` / `Atan2`）基于 `FP` 查找表（`SinLut`、`TanLut`、`AcosLut`，`LUT_SIZE = 205887`）与象限归约 `ClampSinValue` 实现。
- **`Torappu.RoundingMode`**：`MathUtil.Float2Int(float v, RoundingMode mode)` 按 `ROUND = 0`、`FLOOR = 1`、`CEIL = 2` 执行浮点到整数转换。

### 2.2 容差比较 `MathUtil`

`Torappu.MathUtil` 中的大小比较函数统一以静态常量 `FP_LARGE_EPS`（`LARGE_EPS = 1E-05`）作为容差 $\varepsilon$（另有 `FP_HUGE_EPS` 对应 `HUGE_EPS = 0.01`）：

- `GT(a, b)`：$a > b + \varepsilon$
- `GE(a, b)`：$a > b - \varepsilon$
- `LT(a, b)`：$a < b - \varepsilon$
- `LE(a, b)`：$a < b + \varepsilon$
- `RELATIVE_GT(a, b)`：$a > b + \varepsilon \cdot \max(|a|, |b|)$

此外，`MathUtil` 提供 `CompareFP(lhs, rhs, CompareType)` 与 `GetCompareFuncFP(CompareType)`（通过静态委托缓存 `s_ltFunc`..`s_equalsFunc` 派发）、近似相等判定 `Equals` / `Similar` / `SimilarButInSmallDiff`，以及帧容差判定 `IsInOneFrame` 与 `IsInHalfFrame`（其中 `IsInHalfFrame(FP)` 直接比较 `LT(v, GlobalConsts.HALF_FIXED_DELTA_TIME_FP)`，后者由 `0.5f * Time.fixedDeltaTime` 初始化）。

---

## 3. 双 RNG 流与底层算法

### 3.1 确定性与非确定性双流分离

`BattleController` 持有两路静态随机句柄，将影响战斗演算结果的随机事件与表现层随机事件隔离：

- **`s_randomImp`**（静态偏移 `0x30`，`get_randomImp()`）：**关键逻辑随机流**，驱动伤害、闪避、索敌、PRD 等决定战斗结果的逻辑。
- **`s_randomTrivial`**（静态偏移 `0x38`，`get_randomTrivial()`）：**非关键/表现随机流**，用于不影响逻辑确定性的视觉或表现随机。
- **种子重置与独立流**：
  - `BattleController.m_randomSeed`（`ObscuredInt`，偏移 `0x180`）存储加密随机种子。
  - `ResetSeed(int newSeed)` 同时以同一种子重建 `s_randomImp`（`+0x30`）与 `s_randomImp2`（`+0x38`），触发 `m_onResetSeed` 回调并调用 `RandomExtensions.ResetPRDRandom()`。
  - 地图自身另维护独立随机流 `Map.m_randomWrapper`。

### 3.2 核心算法：`Torappu.LegacyRandom` 与 `IBattleRandom` 双实现

- **核心 RNG 算法**：`BattleRandomFactory.Create(int seed)` → `BattleRandomWrapper..ctor(seed)` → `Torappu.RandomFactory.Create(seed, 0)`。因 `type = 0` 落入 `default:` 分支，**实际实例化的是 `Torappu.LegacyRandom`**（经典 Knuth 减法同余 RNG：`MBIG = 2147483647`、`MSEED = 161803398`，与旧版 .NET `System.Random` 算法一致，避免跨平台实现漂移）。尽管客户端同时打包了 `Rei.Random.MersenneTwister`（`N = 624, M = 397`，继承自 `Rei.Random.RandomBase`），战斗核心默认未使用 MT19937。
- **`IBattleRandom` 实现类**：[dump.cs](../assets/il2cpp/dump.cs) 中实现 `IBattleRandom` 接口（25 个虚表槽位）的类共 2 个：
  1. **`Torappu.Battle.BattleRandomWrapper`**：标准战斗随机包装器，持有 `private Random m_random; // 0x10`，委托给 `System.Random` 与 `RandomExtensions`。
  2. **`Torappu.Battle.AutoChess.AutoChessRandomWrapper`**：自走棋模式专用实现，内部使用 `AutoChessRandomWrapper.AutoChessRandom`（继承 `Torappu.LegacyRandom`，含 `CACHE_RESULT_COUNT = 2000` 缓存数组及 `HASH_BUCKET_COUNT = 61`），通过 `_CalculateHash` 与 `_EnsureRandomCache` 按调用类型和参数哈希定位游标。

---

## 4. `UniformWithWeight` 与 PRD 伪随机分布

### 4.1 `Dice` 与 `UniformWithWeight` 的 RNG 消耗边界

- **`RandomExtensions.Dice(float/FP)`**：仅在 `prob <= 0` 时短路直接返回 `false`（不消耗 RNG）；**当 `prob >= 1` 时仍会正常消耗 1 次 RNG** 再比较 `MathUtil.LE(roll, prob)`。
- **`RandomExtensions.UniformWithWeight<T>`**：无条件累加总权重并调用 `Range(0, totalWeight)`（**即使仅 1 项也消耗 1 次 RNG**）；若总权重为 0（唯一项权重为 0），因 `roll = 0` 在首项满足 `MathUtil.LE(0, 0)` 而返回第 0 项。

### 4.2 两套 PRD 伪随机分布机制

1. **单位级 PRD（`RandomExtensions.DicePRD`）**：
   - 以 `entity.GetPRDEntityHash(category)` 为键查询静态字典 `s_prdMultiplierDict`（偏移 `0x0`），取得历史连续失败次数 `prevFail`（默认 `0`），本次倍率 `n = prevFail + 1`；
   - 若 `maxMultiplier > 0 && n >= maxMultiplier`：**必定触发**（重置计数为 `0` 并返回 `true`）；
   - 否则按 `Dice(random, baseProb * n)` 掷骰：成功则重置计数为 `0` 返回 `true`，失败则写回 `n` 返回 `false`。
   - `BObject` 通过 `m_prdCounter`（`+0x28`）、`m_prdSubEntities`（`+0x30`）及 `IPRDRandomEntity` 接口维护实体与子实体哈希。
2. **查表式全局黑板 PRD（`Nodes.DicePRD` / `_GetPrdBaseProb`）**：
   - 以 `RoundToInt(prob * 100)` 索引 `BattleMiscDB.data.prdBaseProbs`（101 项常量表，越界取末项）；
   - 以 `"prd#" + key` 在 `BattleGlobalBlackboard`（`scope = 2`）维护失败次数 `n`；
   - 掷 `randomImp.Dice(baseProb * (n + 1))`；命中清 `0`，未命中写回 `n + 1`。

---

## 5. 字段偏移与常量布局

### 5.1 `Torappu.FP` 与 `Torappu.ObscuredFP`（`L1525979`, `L1526054-L1526105`）

- **`ObscuredFP` 实例字段**：`private ObscuredLong _serializedValue; // 0x0`
- **`FP` 实例字段**：`public long _serializedValue; // 0x0`（Q32.32 定点原始 64 位整数表示）
- **`FP` 编译期常量（`const`）**：
  - `MAX_VALUE = 9223372036854775807`（`long.MaxValue`）
  - `MIN_VALUE = -9223372036854775808`（`long.MinValue`）
  - `NUM_BITS = 64`
  - `FRACTIONAL_PLACES = 32`
  - `ONE = 4294967296`（`2^32`）
  - `TEN = 42949672960`（`10 * 2^32`）
  - `HALF = 2147483648`（`2^31`）
  - `PI_TIMES_2 = 26986075409`
  - `PI = 13493037704`
  - `PI_OVER_2 = 6746518852`
  - `LUT_SIZE = 205887`
- **`FP` 静态只读字段（`static readonly`）**：

| 静态字段 | 类型 | 静态字段偏移 | 静态字段 | 类型 | 静态字段偏移 |
|---|---|---:|---|---|---:|
| `Precision` | `Decimal` | `0x0` | `EN5` | `FP` | `0x78` |
| `MaxValue` | `FP` | `0x10` | `EN6` | `FP` | `0x80` |
| `MinValue` | `FP` | `0x18` | `EN7` | `FP` | `0x88` |
| `One` | `FP` | `0x20` | `EN8` | `FP` | `0x90` |
| `Ten` | `FP` | `0x28` | `Epsilon` | `FP` | `0x98` |
| `Half` | `FP` | `0x30` | `Pi` | `FP` | `0xA0` |
| `Zero` | `FP` | `0x38` | `PiOver2` | `FP` | `0xA8` |
| `PositiveInfinity` | `FP` | `0x40` | `PiTimes2` | `FP` | `0xB0` |
| `NegativeInfinity` | `FP` | `0x48` | `PiInv` | `FP` | `0xB8` |
| `NaN` | `FP` | `0x50` | `PiOver2Inv` | `FP` | `0xC0` |
| `EN1` | `FP` | `0x58` | `Deg2Rad` | `FP` | `0xC8` |
| `EN2` | `FP` | `0x60` | `Rad2Deg` | `FP` | `0xD0` |
| `EN3` | `FP` | `0x68` | `LutInterval` | `FP` | `0xD8` |
| `EN4` | `FP` | `0x70` | `AcosLut` / `SinLut` / `TanLut` | `long[]` | `0xE0` / `0xE8` / `0xF0` |

> `FP..cctor` 负责初始化上述静态常量与三角查找表（`GenerateAcosLut`、`GenerateSinLut`、`GenerateTanLut`）。

### 5.2 `Torappu.TSMath`、`Torappu.MathUtil` 与 `Torappu.RoundingMode`

- **`Torappu.TSMath`（`L1526320`）静态字段**：`Pi`（`FP`, `0x0`）、`PiOver2`（`FP`, `0x8`）、`Epsilon`（`FP`, `0x10`）、`Deg2Rad`（`FP`, `0x18`）、`Rad2Deg`（`FP`, `0x20`）。
- **`Torappu.MathUtil`（`L1525564`）静态字段与常量**：
  - `FP_LARGE_EPS`（`FP`, `0x0`）、`FP_HUGE_EPS`（`FP`, `0x8`）
  - 比较委托缓存：`s_ltFunc`（`0x10`）、`s_leFunc`（`0x18`）、`s_gtFunc`（`0x20`）、`s_geFunc`（`0x28`）、`s_equalsFunc`（`0x30`）
  - 常量：`LARGE_EPS = 1E-05`、`HUGE_EPS = 0.01`、`SIN30 = 0.5`、`COS30 = 0.8660254`、`SQRT2 = 1.41421356`
- **`Torappu.RoundingMode`（`L1519548`）**：`ROUND = 0`、`FLOOR = 1`、`CEIL = 2`。

### 5.3 RNG 相关字段与常量

| 类名（`dump.cs` 行号） | 字段 / 常量 | 偏移 / 值 | 说明 |
|---|---|---|---|
| `BattleController` (`L386837`) | `s_randomImp` (`IBattleRandom`) | 静态 `0x30` | 关键逻辑随机流 |
| `BattleController` (`L386837`) | `s_randomTrivial` (`IBattleRandom`) | 静态 `0x38` | 非关键/表现随机流 |
| `BattleController` (`L386837`) | `m_randomSeed` (`ObscuredInt`) | 实例 `0x180` | 加密随机种子 |
| `BattleRandomWrapper` (`L427327`) | `m_random` (`Random`) | 实例 `0x10` | 默认实例化为 `Torappu.LegacyRandom` |
| `AutoChessRandom` (`L486911`) | `CACHE_RESULT_COUNT` / `HASH_BUCKET_COUNT` | `2000` / `61` | 缓存大小与哈希桶数 |
| `Torappu.RandomExtensions` (`L93444`) | `s_prdMultiplierDict` | 静态 `0x0` | 单位级 PRD 失败次数字典 |
| `Torappu.Battle.BObject` (`L389536`) | `m_prdCounter` / `m_prdSubEntities` | 实例 `0x28` / `0x30` | 实体级 PRD 计数与子实体哈希列表 |
| `Torappu.LegacyRandom` (`L1563329`) | `MBIG` / `MSEED` | `2147483647` / `161803398` | Knuth 减法同余常数 |
| `Rei.Random.MersenneTwister` (`L1563093`) | `N` / `M` | `624` / `397` | MT19937 状态向量常数 |

---

## 6. 参考源码索引

### 6.1 定点数与数学库索引（`Torappu.FP`、`ObscuredFP`、`TSMath`、`MathUtil`）

| 章节 | 类与方法（2.8.01 RVA） | 机制要点 |
|---|---|---|
| §1 | `FP::.ctor(long)` (`0x691D50`)<br>`FP::.ctor(int)` (`0x6A5BD80`)<br>`FP::.cctor()` (`0x6A5B670`)<br>`FP::get_RawValue()` (`0x706310`)<br>`Blackboard::GetFP` (`0x2379BB0`) | 长整型原始值构造<br>整型构造<br>初始化静态常量与三角查找表<br>读取原始 64 位整数<br>经单精度 `float * 2^32` 截断转定点 |
| §1 | `FP::Sign` (`0x6A5AFE0`)<br>`FP::Abs` (`0x6A59070`)<br>`FP::FastAbs` (`0x6A59CF0`)<br>`FP::op_Addition` / `FastAdd` (`0x48D1350`)<br>`FP::OverflowAdd` (`0x6A5ACF0`)<br>`FP::op_Subtraction` / `FastSub` (`0x6A5A070`)<br>`FP::OverflowSub` (`0x6A5AEF0`)<br>`FP::AddOverflowHelper` (`0x6A59380`)<br>`FP::op_Multiply` / `FastMul` (`0x6A59ED0`)<br>`FP::OverflowMul` (`0x6A5AD30`)<br>`FP::CountLeadingZeroes` (`0x6A59C30`)<br>`FP::op_Division` (`0x6A5BD90`)<br>`FP::op_Modulus` (`0x6A5C160`)<br>`FP::FastMod` (`0x6A59EC0`)<br>`FP::op_UnaryNegation` (`0x6A5C1A0`) | 符号函数<br>绝对值<br>快速绝对值<br>加法（共用 RVA）<br>带溢出检查加法<br>减法（共用 RVA）<br>带溢出检查减法<br>溢出检查辅助<br>128 位右移 32 位截断乘法（共用 RVA）<br>带溢出检查乘法<br>前导零计数<br>第 33 位舍入、溢出饱和、除零返回 `-1`<br>取模<br>快速取模<br>一元取负 |
| §1 | `FP::op_Equality` (`0x48D13A0`)<br>`FP::op_Inequality` (`0x6234C40`)<br>`FP::op_GreaterThan` (`0x6234C30`)<br>`FP::op_LessThan` (`0x6234C60`)<br>`FP::op_GreaterThanOrEqual` (`0x6234C20`)<br>`FP::op_LessThanOrEqual` (`0x6234C50`)<br>`FP::Equals(object)` (`0x6A59C60`)<br>`FP::GetHashCode` (`0x6A5AC00`)<br>`FP::Equals(FP)` (`0x4C94B70`)<br>`FP::CompareTo(FP)` (`0x6A59BB0`)<br>`FP::ToString` (`0x6A5B600`)<br>`FP::IsInfinity` (`0x6A5AC10`)<br>`FP::IsNaN` (`0x6A5AC90`) | `==`<br>`!=`<br>`>`<br>`<`<br>`>=`<br>`<=`<br>对象相等判定（Slot 0）<br>哈希计算（Slot 2）<br>值相等判定（Slot 4）<br>大小比较（Slot 5）<br>字符串格式化（Slot 3）<br>无穷判定<br>NaN 判定 |
| §1 | `FP::op_Implicit(long)` (`0x6A5C140`)<br>`FP::op_Explicit(FP) -> long` (`0x6A5BF70`)<br>`FP::op_Implicit(float)` (`0x6A5C130`)<br>`FP::op_Explicit(FP) -> float` (`0x6A5C040`)<br>`FP::op_Implicit(double)` (`0x6A5C150`)<br>`FP::op_Explicit(FP) -> double` (`0x6A5BF80`)<br>`FP::op_Explicit(Decimal)` (`0x6A5BFA0`)<br>`FP::op_Explicit(FP) -> Decimal` (`0x6A5C060`)<br>`FP::op_Implicit(int)` (`0x6A5C120`)<br>`FP::AsFloat` (`0x6A59480`)<br>`FP::AsInt` (`0x6A594E0`)<br>`FP::AsLong` (`0x6A59530`)<br>`FP::AsDouble` (`0x6A59420`)<br>`FP::AsDecimal` (`0x6A593B0`)<br>`FP::ToFloat` (`0x6A5B560`)<br>`FP::ToInt` (`0x6A5B5B0`)<br>`FP::FromFloat` (`0x6A5A090`)<br>`FP::FromRaw` (`0x154B7D0`) | `long -> FP`<br>`FP -> long`<br>`float -> FP`（经 `float * 2^32` 截断）<br>`FP -> float`<br>`double -> FP`<br>`FP -> double`<br>`Decimal -> FP`<br>`FP -> Decimal`<br>`int -> FP`<br>实例转 `float`<br>实例转 `int`<br>实例转 `long`<br>实例转 `double`<br>实例转 `Decimal`<br>静态转 `float`<br>静态转 `int`<br>静态由 `float` 构造<br>静态由原始 `long` 构造（与 `TSMath.Ceiling` 同址） |
| §1 | `ObscuredFP::.ctor(FP)` (`0x6A5CAE0`)<br>`ObscuredFP::SetNewCryptoKey` (`0x6A5C930`)<br>`ObscuredFP::Decrypt` (`0x6A5C700`)<br>`ObscuredFP::_InternalDecrypt` (`0x6A5CA60`)<br>`ObscuredFP::AsFloat` / `AsInt` (`0x6A5C210` / `0x6A5C2A0`)<br>`ObscuredFP::op_Implicit(FP / float / ObscuredFP)` (`0x6A5CD40` / `0x6A5CD80` / `0x6A5CD70`)<br>`ObscuredFP::op_Explicit(ObscuredFP) -> float` (`0x6A5CCB0`)<br>`ObscuredFP::op_Addition` / `op_Subtraction` / `op_Multiply` / `op_Division` (`0x6A5CB60` / `0x6A5CEC0` / `0x6A5CE00` / `0x6A5CC00`)<br>`ObscuredFP::Equals` / `GetHashCode` / `ToString` (`0x6A5C710`, `0x6A5C860` / `0x6A5C8D0` / `0x6A5C9C0`)<br>`ObscuredFP::CompareTo` (`0x6A5C610`, `0x6A5C690`, `0x6A5C330`, `0x6A5C3B0`) | 加密构造<br>设置混淆密钥<br>公开解密接口<br>内部解密逻辑<br>解包转 `float` / `int`<br>隐式转换重载<br>显式转 `float`<br>加密算术运算符重载<br>相等性、哈希与格式化<br>比较接口实现（`ObscuredFP` / `FP` / `float` / `object`） |
| §2 | `FP::Floor` (`0x6A5A080`)<br>`FP::Ceiling` (`0x6A59AC0`)<br>`FP::Round` (`0x6A5AF30`)<br>`FP::Sqrt` (`0x6A5B260`)<br>`FP::Sin` / `FastSin` (`0x6A5B000` / `0x6A59F00`)<br>`FP::ClampSinValue` (`0x6A59B30`)<br>`FP::Cos` / `FastCos` (`0x6A59BC0` / `0x6A59D00`)<br>`FP::Tan` (`0x6A5B3A0`)<br>`FP::Atan` / `Atan2` (`0x6A59A60` / `0x6A59600`)<br>`FP::Asin` / `Acos` (`0x6A59580` / `0x6A590F0`)<br>`FP::GenerateAcosLut` / `GenerateSinLut` / `GenerateTanLut` (`0x6A5A0F0` / `0x6A5A400` / `0x6A5A750`) | 向 $-\infty$ 截断向下取整<br>向 $+\infty$ 进位向上取整<br>银行家舍入（四舍六入五成双）<br>定点开方<br>正弦查找<br>LUT 象限归约<br>余弦查找<br>正切查找<br>反正切<br>反正弦 / 反余弦<br>三角查找表构建 |
| §2 | `TSMath::.cctor` (`0x6A5E150`)<br>`TSMath::Sqrt` (`0x6A5E0B0`)<br>`TSMath::Max(FP, FP)` / `Min` / `Max(3)` (`0x6A5DDB0` / `0x6A5DE90` / `0x6A5DE10`)<br>`TSMath::Clamp` (`0x6A5D940`)<br>`TSMath::Absolute` (`0x6A5D400`)<br>`TSMath::Sin` / `Cos` / `Tan` (`0x6A5DFA0` / `0x6A5D9C0` / `0x6A5E100`)<br>`TSMath::Asin` / `Acos` / `Atan` / `Atan2` (`0x6A5D530` / `0x6A5D4E0` / `0x6A5D5E0` / `0x6A5D580`)<br>`TSMath::Floor` / `Ceiling` / `Round` (`0x6A5DA70` / `0x154B7D0` / `0x6A5DEF0`)<br>`TSMath::Sign` / `Abs` (`0x6A5DF40` / `0x6A5D3B0`)<br>`TSMath::Distance` / `Lerp` / `SmoothStep` (`0x6A5DA10` / `0x6A5DD20` / `0x6A5DFF0`)<br>`TSMath::Barycentric` / `CatmullRom` / `Hermite` (`0x6A5D670` / `0x6A5D750` / `0x6A5DAC0`) | 静态常量初始化<br>开方<br>最值<br>区间裁剪<br>矩阵绝对值<br>三角函数封装<br>反三角函数封装<br>取整（`Ceiling` 与 `FP.FromRaw` 同址，仅透传 `return a1`）<br>符号与绝对值<br>距离与插值<br>曲线插值 |
| §2 | `MathUtil::.cctor` (`0x6A45120`)<br>`MathUtil::RoundToInt` (`0x6A448F0`)<br>`MathUtil::FloorToInt` (`0x6A42CA0`)<br>`MathUtil::CeilToInt` (`0x6A41DE0`)<br>`MathUtil::Round(FP, int)` / `Floor(FP, int)` / `Ceil(FP, int)` (`0x6A449A0` / `0x6A42D10` / `0x6A41E60`)<br>`MathUtil::Clamp01` / `Clamp(FP, FP, FP)` (`0x6A42070` / `0x6A42140`)<br>`MathUtil::Clamp(float...)` / `ClampLong` (`0x6A421B0` / `0x6A42120`)<br>`MathUtil::Float2Int` (`0x6A42C50`)<br>`MathUtil::FloorToLong` / `RoundToLong` / `CeilToLong` (`0x6A42D00` / `0x6A44950` / `0x6A41E40`)<br>`MathUtil::DivideAndCeil` (`0x6A42650`)<br>`MathUtil::GT` / `RELATIVE_GT` / `GE` / `LT` / `LE` (`0x6A42EC0` / `0x6A44720` / `0x6A42E00` / `0x6A43A10` / `0x6A43960`)<br>`MathUtil::Equals` / `Similar` / `SimilarButInSmallDiff` (`0x6A42950` / `0x6A44B40` / `0x6A44A90`)<br>`MathUtil::CompareFP` / `GetCompareFuncFP` (`0x6A422A0` / `0x6A42F80`)<br>`MathUtil::IsZero(FP)` / `IsZero(TSVector2)` / `Between` (`0x6A43680` / `0x6A43600` / `0x6A41BB0`)<br>`MathUtil::IsInOneFrame(FP, FP)` / `IsInHalfFrame(FP)` (`0x6A435A0` / `0x6A43470`)<br>`MathUtil::IsInOneFrame(float)` / `IsInHalfFrame(float)` (`0x6A43570` / `0x6A43500`)<br>`MathUtil::Lerp` / `InverseLerp` / `Square` / `ModOne` (`0x6A43AE0` / `0x6A43360` / `0x6A45090` / `0x6A43FE0`)<br>`GlobalConsts::.cctor` (`0x6A40240`) | 初始化 `FP_LARGE_EPS` / `FP_HUGE_EPS` 与比较委托<br>直接调用 `FP.Round(a).AsInt()`（银行家舍入）<br>定点向下取整转 `int`<br>定点向上取整转 `int`<br>指定小数位取整<br>定点数区间裁剪<br>浮点 / 长整型裁剪<br>按 `RoundingMode` 浮点转整数<br>`double` 转 `long`<br>整数除法向上取整<br>以 `FP_LARGE_EPS` (`1E-05`) 为容差比较<br>近似相等比较<br>通用比较派发<br>零值与区间判定<br>定点版帧容差判定（比较 `HALF_FIXED_DELTA_TIME_FP`）<br>浮点版帧容差判定<br>线性插值、平方、取小数部分<br>初始化 `HALF_FIXED_DELTA_TIME_FP` (`+0x48`) |

### 6.2 随机数体系与 PRD 索引

| 章节 | 类与方法（2.8.01 RVA） | 机制要点 |
|---|---|---|
| §3 | `BattleController::get_randomImp` (`0x67B1D0`)<br>`BattleController::get_randomTrivial` (`0x67B300`)<br>`BattleController::ResetSeed()` (`0x6674D0`)<br>`BattleController::ResetSeed(int)` (`0x667250`)<br>`BattleController::ResetImpRandom` (`0x667120`)<br>`Map::m_randomWrapper` (`0x8FBFE0`) | 读取关键逻辑随机流 `s_randomImp` (`+0x30`)<br>读取表现随机流 `s_randomTrivial` (`+0x38`)<br>无参重置随机种子<br>以同一种子重建双流并调用 `ResetPRDRandom`<br>替换关键逻辑随机实例<br>地图独立随机流访问 |
| §3 | `BattleRandomFactory::Create()` (`0x94A930`)<br>`BattleRandomFactory::Create(int)` (`0x94AA20`)<br>`RandomFactory::Create(int, int)` (`0x6A948B0`)<br>`Torappu.LegacyRandom` (`0x68613B0` ~ `0x6861880`)<br>`Rei.Random.MersenneTwister` (`0x68618B0` ~ `0x6861B60`) | 创建默认战斗随机实例<br>按种子创建 `BattleRandomWrapper`<br>`type = 0` 落入 `default:` 实例化 `LegacyRandom`<br>Knuth 减法同余 RNG（`MBIG` / `MSEED`）<br>MT19937 实现（`N=624, M=397`），核心战斗默认未选用 |
| §3 | `BattleRandomWrapper::.ctor()` / `.ctor(int)` (`0x94B7F0` / `0x94B720`)<br>`BattleRandomWrapper::Reset()` / `Reset(int)` (`0x94B630` / `0x94B5B0`)<br>`BattleRandomWrapper::Value()` (`0x94B6A0`)<br>`BattleRandomWrapper::Next()` / `Next(int)` / `Next(int, int)` (`0x94AE70` / `0x94ADD0` / `0x94AF00`)<br>`BattleRandomWrapper::NextDouble()` (`0x94AD40`)<br>`BattleRandomWrapper::Range(int)` / `Range(float)` / `Range(double)` / `Range(FP)` (`0x94B370` / `0x94B430` / `0x94B4F0` / `0x94B2B0`)<br>`BattleRandomWrapper::RandomVector2(Vector2)` / `(Vector2, Vector2)` (`0x94B050` / `0x94B0F0`)<br>`BattleRandomWrapper::RandomVector3` / `RandomDirectionV2` (`0x94B1C0` / `0x94AFC0`)<br>`BattleRandomWrapper::Dice(float)` / `Dice(FP)` (`0x94ACA0` / `0x94AC00`)<br>`BattleRandomWrapper::Shuffle<T>(IList<T>)` / `(IList<T>, int)` (`0x4745620`~`0x4745A60` / `0x47454E0`, `0x4745B70`)<br>`BattleRandomWrapper::AdvancedShuffle<T>` (`0x4745360`)<br>`BattleRandomWrapper::UniformWithWeight<T>(IList<T>)` / `(..., Func)` (`0x4745F10`, `0x4746060` / `0x4746190`)<br>`BattleRandomWrapper::Uniform<T>` / `SortByWeight<T>` (`0x47462F0`~`0x47466A0` / `0x4745CB0`, `0x4745DE0`)<br>`BattleRandomWrapper::DicePRD` (`0x94AB20`) | 标准包装器构造（Slot 0/1）<br>重置与按种子重置（Slot 4/5）<br>采样 `[0, 1)` 浮点值（Slot 6）<br>整数采样（Slot 7/8/9）<br>双精度采样（Slot 10）<br>区间采样（Slot 11/12/13/14）<br>二维随机向量（Slot 15/16）<br>三维随机向量与随机二维方向（Slot 17/18）<br>概率掷骰（Slot 19/20）<br>列表洗牌泛型实例（Slot 21/22）<br>高级洗牌泛型实例（Slot 23）<br>加权随机泛型实例（Slot 24/25）<br>等权采样与按权排序泛型实例（Slot 26/27）<br>单位级 PRD 掷骰（Slot 28） |
| §3 | `AutoChessRandomWrapper::.ctor(int)` (`0xC548B0`)<br>`AutoChessRandomWrapper::Reset()` / `Reset(int)` (`0xC53F80` / `0xC53E20`)<br>`AutoChessRandomWrapper::Value()` (`0xC540C0`)<br>`AutoChessRandomWrapper::Next()` / `Next(int)` / `Next(int, int)` (`0xC53530` / `0xC53460` / `0xC53360`)<br>`AutoChessRandomWrapper::NextDouble()` (`0xC532A0`)<br>`AutoChessRandomWrapper::Range(int)` / `Range(float)` / `Range(double)` / `Range(FP)` (`0xC53D30` / `0xC53C40` / `0xC53B50` / `0xC53A00`)<br>`AutoChessRandomWrapper::RandomVector2(Vector2)` / `(Vector2, Vector2)` (`0xC537D0` / `0xC536A0`)<br>`AutoChessRandomWrapper::RandomVector3` / `RandomDirectionV2` (`0xC538C0` / `0xC535F0`)<br>`AutoChessRandomWrapper::Dice(float)` / `Dice(FP)` (`0xC531D0` / `0xC530C0`)<br>`AutoChessRandomWrapper::Shuffle<T>(IList<T>)` / `(IList<T>, int)` (`0x473FF10`~`0x4740750` / `0x4740060`, `0x47405D0`)<br>`AutoChessRandomWrapper::AdvancedShuffle<T>` (`0x473FD30`)<br>`AutoChessRandomWrapper::UniformWithWeight<T>(IList<T>)` / `(..., Func)` (`0x4740B80`, `0x4740EB0` / `0x4740D10`)<br>`AutoChessRandomWrapper::Uniform<T>` / `SortByWeight<T>` (`0x4741020`~`0x4741490` / `0x47408A0`, `0x4740A10`)<br>`AutoChessRandomWrapper::DicePRD` (`0xC52F90`)<br>`AutoChessRandomWrapper::_CalculateHash` / `_EnsureRandomCache` (`0xC54170` / `0xC54550`) | 自走棋随机包装器构造（类范围 `0xC52F90` ~ `0xC54AD0`）<br>重置与按种子重置（Slot 4/5）<br>采样浮点值（Slot 6）<br>整数采样（Slot 7/8/9）<br>双精度采样（Slot 10）<br>区间采样（Slot 11/12/13/14）<br>二维随机向量（Slot 15/16）<br>三维随机向量与随机二维方向（Slot 17/18）<br>概率掷骰（Slot 19/20）<br>列表洗牌泛型实例（Slot 21/22）<br>高级洗牌泛型实例（Slot 23）<br>加权随机泛型实例（Slot 24/25）<br>等权采样与按权排序泛型实例（Slot 26/27）<br>单位级 PRD 掷骰（Slot 28）<br>哈希桶游标定位与 2000 项随机缓存维护 |
| §4 | `RandomExtensions::Dice` (`0x1ADA6C0`)<br>`RandomExtensions::UniformWithWeight<T>` (`0x4840E10`)<br>`RandomExtensions::DicePRD` (`0x1ADA260`)<br>`RandomExtensions::ResetPRDRandom` (`0x1ADB0F0`)<br>`BObject::GetPRDEntityHash` (`0x6B6180`)<br>`BObject::AllocatePRDEntitySubHash` (`0x6B5E30`)<br>`BObject::ResetPRDEntity` (`0x6B63B0`)<br>`Nodes.DicePRD::Execute` (`0x11B2AD0`)<br>`Nodes.DicePRD::_GetPrdBaseProb` (`0x11B3020`) | `prob <= 0` 短路，`prob >= 1` 仍消耗 RNG<br>无条件累加并调用 `Range(0, totalWeight)`（范围 `0x1ADA260` ~ `0x1ADB1B0` 含泛型）<br>查 `s_prdMultiplierDict` 执行单位级 PRD<br>清空单位级 PRD 历史计数<br>`IPRDRandomEntity` 获取哈希（Slot 19）<br>分配子实体 PRD 哈希（Slot 20）<br>重置实体 PRD 状态（Slot 21）<br>查表式全局黑板 PRD（`scope = 2`，键 `"prd#" + key`）<br>以 `RoundToInt(prob * 100)` 索引 `prdBaseProbs`（101 项） |
