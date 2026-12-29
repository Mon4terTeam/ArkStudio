# 克里斯滕 (`char_krst` — Pure-C++ Native Manifest v2)

- **Chassis / Visual**: `external_spine(assets/char_krst/spine/kristen.skel)` (`CASTER` / `corecaster`)
- **Stats**: HP `1800`, ATK `680`, DEF `150`, MR `20.0`, Block `1`, Cost `20`, BAT `1.6s`, ASPD `100.0`
- **Skills** (unified inside `char_krst.manifest.json` -> `operators[0].skills[]`, `selected_skill_slot=1`):
  - S1 `sk_astral_1` (星轨构筑, `CastSkill`) [default selected]
  - S2 `sk_astral_2` (棱镜折射矩阵, `CastSkill`)
- **AB Dependencies**: `base_operator=`, `extra_skills=['sktok_empty']`, `extra_enemies=[]`, `extra_skill_icons=['skchr_amgoat_1', 'skchr_amgoat_2']`, `extra_skins=[]`, `extra_buffs=[]`, `extra_tokens=[]`, `extra_projectiles=['projectile_enemy_cstlrs', 'projectile_enemy_cstlrs_2']`, `extra_effects=['common_slow_01', 'enemy_cstlrs_skill_01_start_01', 'enemy_ristar_shield_01']`

## Native `ArkStudioPlayer.exe` Integration (Linux & Windows — Zero Lua!)

1. Ensure all AB dependencies (`preload`) are present in the prepared bundle closure.
2. Set `"custom_manifest_path": "char_krst.manifest.json"` in `battle_config.json`.
3. Switch skills by editing `operators[0].selected_skill_slot` (all skills are bundled inside `operators[0].skills[]`).
