# 熔炉遗嗣，灰烬之冠 (`enemy_custom_cinder_crown` · `BOSS` — Pure-C++ Native Manifest v2)

- **Chassis**: zero-chassis external_spine (`surtr_boss.json`) (`MELEE` / `WALK`)
- **Stats**: HP `60000`, ATK `900`, DEF `650`, MR `35.0`, MoveSpeed `0.55`, BAT `2.4s`, Mass `6`, LP `2`
- **OnBorn Buffs**: `['cinder_on_hit_shred', 'cinder_cleave_timer']` | **Custom Buffs**: 17
- **AB Dependencies**: `base_enemy=`, `summon_enemies=['enemy_1007_slime']`, `extra_buffs=[]`, `extra_tokens=[]`, `extra_projectiles=[]`, `extra_effects=['lava2_skill02_hit', 'lava2_skill02_range', 'surtr_attack_01_hit', 'surtr_buff_01_start', 'surtr_skill_01_hit', 'surtr_skill_02_buff', 'surtr_skill_02_start', 'surtr_skill_03_buff', 'surtr_skill_03_buff_02', 'surtr_skill_03_buff_03_b', 'surtr_skill_03_buff_04', 'surtr_skill_03_start', 'surtr_skill_03_start_02']`

## Native `ArkStudioPlayer.exe` Integration (Linux & Windows — Zero Lua!)

1. Copy this export folder (including `assets/spine/`) alongside your battle workspace; any `extra_effects` / `summon_enemies` / `extra_buffs` are preloaded automatically by `CustomInjector`.
2. Set `"custom_manifest_path": "enemy_custom_cinder_crown.manifest.json"` (or embed inline under `"custom_manifest"`) in `battle_config.json`.
3. Reference `"enemy_custom_cinder_crown"` directly in your custom map's `LevelData.waves` (`enemyDbRefs` + `SPAWN` action)!
