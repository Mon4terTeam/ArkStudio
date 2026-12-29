#pragma once

#include "../il2cpp.h"

namespace ark::engine::custom_map {

// Instantiates the official Arknights battle scene framework (BATTLE, UILoader,
// BattleController, Scheduler, Map, GridRangeDrawer, blank MapGraphic, DeathArea,
// RaycastColliders, ArtCollection, BattleFactory, InputManager, EventSystem, and
// BattleLauncher) directly inside Unity's built-in `empty_scene` using only common
// client runtime assets (`battle/[pack]common` and `arts/[pack]common/missing`).
// Eliminates any need for a donor stage `.unity` host shell (such as `main_01-07`)
// on standalone custom maps.
void BootstrapEmptyBattleScene(il2cpp::Runtime& rt);

}  // namespace ark::engine::custom_map
