# ArkStudio 扩展包 (`ark-pack-v1`)

`ark-battle/packs/` 存放可按需挂载、可声明依赖的共享机制包与玩法扩展包。启动 `ArkStudioPlayer` 前由统一的 `LaunchAssembler` 展开依赖图、检查冲突并一次性装配；未被引用的扩展包不会加载。

## 目录约定

- `packs/mechanics/<name>/pack.json`：跨模式共享机制包（例如 `mech.disorder_ep` 紊乱损伤）。
- `packs/autochess/*.pack.json`：卫戍协议扩展包（同一个包内同时定义服务端规则、客户端数值以及依赖的 Buff/自定义元素/脚本）。
- `custom_units/exports/*/*.manifest.json`：自定义干员/领袖清单，支持顶层 `"pack"` 声明 `id` 与 `requires`（例如 `"requires": ["mech.disorder_ep"]`）。

## 最小示例

```json
{
  "schema": "ark-pack-v1",
  "id": "ac.mod.example",
  "name": "示例扩展包",
  "description": "一句话说明效果",
  "kind": "mode_mod",
  "modes": ["autochess"],
  "requires": ["mech.disorder_ep"],
  "conflicts": [],
  "overrides": [],
  "contributions": {
    "autochess": {
      "server": {
        "rule_overrides": [
          { "name": "example_rule", "bond_layer_multipliers": { "yanShip": 2.0 } }
        ]
      },
      "client": {
        "effect_buffs": {
          "bondeffect_yan_2": { "0:atk_base": 0.8 }
        }
      }
    },
    "manifest": {
      "scripts": [{ "id": "my_hook", "source_file": "my_hook.js" }]
    }
  },
  "extensions": {}
}
```

> `kind`、`modes`、`contributions` 和 `extensions` 均为开放字段：未来接入集成战略或其他模式时，可直接新增命名空间并注册对应的 `ContributionHandler`，无需重构既有包结构。
