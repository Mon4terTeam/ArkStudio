# 测试干员1 (`char_custom_test1` — Pure-C++ Native Manifest v2)

- **Chassis / Visual**: `external_spine(assets/char_custom_test1/spine/sharp.skel)` (`WARRIOR` / `primguard`)
- **Stats**: HP `2000`, ATK `500`, DEF `500`, MR `20.0`, Block `2`, Cost `12`, BAT `1.2s`, ASPD `100.0`
- **Skills** (unified inside `char_custom_test1.manifest.json` -> `operators[0].skills[]`, `selected_skill_slot=1`):
  - S1 `sk_custom_test1_1` (预备！, `CastSkillWithLimitTimes`) [default selected]
  - S2 `sk_custom_test1_2` (破锋连击, `ReplacementSkill`)
- **AB Dependencies**: `base_operator=`, `extra_skills=['sktok_empty']`, `extra_enemies=[]`, `extra_skill_icons=['skchr_graceb_1', 'skchr_graceb_2']`, `extra_skins=[]`, `extra_buffs=['c2e_cold', 'c2e_freeze[double_cold][freeze_key]']`, `extra_tokens=[]`, `extra_projectiles=[]`, `extra_effects=[]`

## Native `ArkStudioPlayer.exe` Integration (Linux & Windows — Zero Lua!)

1. Ensure all AB dependencies (`preload`) are present in the prepared bundle closure.
2. Set `"custom_manifest_path": "char_custom_test1.manifest.json"` in `battle_config.json`.
3. Switch skills by editing `operators[0].selected_skill_slot` (all skills are bundled inside `operators[0].skills[]`).
