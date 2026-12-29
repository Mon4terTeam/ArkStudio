# 歌者 (`char_custom_ember_cantor` — Pure-C++ Native Manifest v2)

- **Chassis / Visual**: `external_spine(assets/char_custom_ember_cantor/spine/singer.skel)` (`SUPPORT` / `ritualist`)
- **Stats**: HP `1680`, ATK `470`, DEF `135`, MR `25.0`, Block `1`, Cost `16`, BAT `1.6s`, ASPD `100.0`
- **Skills** (unified inside `char_custom_ember_cantor.manifest.json` -> `operators[0].skills[]`, `selected_skill_slot=1`):
  - S1 `sk_ember_cantor_1` (礼赞, `CastSkill`) [default selected]
  - S2 `sk_ember_cantor_2` (颂词, `ToggleSkill`)
  - S3 `sk_ember_cantor_3` (悼亡, `CastSkillWithSuspendable`)
- **AB Dependencies**: `base_operator=`, `extra_skills=['sktok_empty']`, `extra_enemies=[]`, `extra_skill_icons=['skchr_cello_1', 'skchr_cello_2', 'skchr_cello_3']`, `extra_skins=[]`, `extra_buffs=[]`, `extra_tokens=[]`, `extra_projectiles=['projectile_enemy_smephi']`, `extra_effects=['agoat2_skill_03_hit_01', 'cello_skill_03_buff_range', 'cello_skill_03_buff_range_end']`

## Native `ArkStudioPlayer.exe` Integration (Linux & Windows — Zero Lua!)

1. Ensure all AB dependencies (`preload`) are present in the prepared bundle closure.
2. Set `"custom_manifest_path": "char_custom_ember_cantor.manifest.json"` in `battle_config.json`.
3. Switch skills by editing `operators[0].selected_skill_slot` (all skills are bundled inside `operators[0].skills[]`).
