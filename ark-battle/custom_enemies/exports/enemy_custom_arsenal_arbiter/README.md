# 女妖之主 (`enemy_custom_arsenal_arbiter` · `BOSS` — Pure-C++ Native Manifest v2)

- **Chassis**: zero-chassis external_spine (`logos_boss.json`) (`MELEE` / `WALK`)
- **Stats**: HP `30000`, ATK `1000`, DEF `500`, MR `30.0`, MoveSpeed `0.45`, BAT `2.2s`, Mass `5`, LP `2`
- **OnBorn Buffs**: `['arbiter_volley_timer', 'arbiter_on_hit_vfx']` | **Custom Buffs**: 7
- **AB Dependencies**: `base_enemy=`, `summon_enemies=[]`, `extra_buffs=['stun']`, `extra_tokens=[]`, `extra_projectiles=[]`, `extra_effects=['logos_attack_hit_01', 'logos_skill2_buff_01', 'logos_skill2_start_01', 'logos_skill3_buff_01', 'logos_skill3_hit_01', 'logos_skill3_range_01', 'logos_skill3_range_end_01', 'logos_skill3_start_01_l', 'logos_skill3_start_02', 'logos_talent_debuff_01', 'logos_talent_hit_01']`

## Native `ArkStudioPlayer.exe` Integration (Linux & Windows — Zero Lua!)

1. Copy this export folder (including `assets/spine/`) alongside your battle workspace; any `extra_effects` / `summon_enemies` / `extra_buffs` are preloaded automatically by `CustomInjector`.
2. Set `"custom_manifest_path": "enemy_custom_arsenal_arbiter.manifest.json"` (or embed inline under `"custom_manifest"`) in `battle_config.json`.
3. Reference `"enemy_custom_arsenal_arbiter"` directly in your custom map's `LevelData.waves` (`enemyDbRefs` + `SPAWN` action)!
