#include "battle_hooks.h"

#include "il2cpp_helpers.h"
#include "native_bindings.h"

#include <MinHook.h>

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstring>
#include <stdexcept>

namespace ark::engine {
namespace {

struct DepthGuard final {
    std::uint32_t& depth;
    explicit DepthGuard(std::uint32_t& d) noexcept : depth(d) { ++depth; }
    ~DepthGuard() noexcept { --depth; }
};

void CheckMh(MH_STATUS status, const char* label) {
    if (status != MH_OK) {
        throw std::runtime_error(std::string("BattleHookBus MinHook error (") + label +
                                 "): " + MH_StatusToString(status));
    }
}

template <typename Fn>
void QueueBinding(il2cpp::Runtime& runtime, native::HookId id, Fn hook, Fn& original, const char* name) {
    auto* target = reinterpret_cast<void*>(runtime.BoundHookAddress(id));
    void* trampoline = nullptr;
    CheckMh(MH_CreateHook(target, std::bit_cast<void*>(hook), &trampoline), name);
    original = std::bit_cast<Fn>(trampoline);
    CheckMh(MH_QueueEnableHook(target), name);
}

template <typename Fn>
void QueueAddress(std::uintptr_t address, Fn hook, Fn& original, const char* name) {
    auto* target = reinterpret_cast<void*>(address);
    void* trampoline = nullptr;
    CheckMh(MH_CreateHook(target, std::bit_cast<void*>(hook), &trampoline), name);
    original = std::bit_cast<Fn>(trampoline);
    CheckMh(MH_QueueEnableHook(target), name);
}

il2cpp::Object* CoerceLoadedAssetToType(il2cpp::Runtime& rt, il2cpp::Object* asset,
                                        il2cpp::Class* expected_cls) {
    if (!asset || !expected_cls) return asset;
    if (rt.IsInstance(asset, expected_cls)) return asset;
    auto* go_cls = rt.TryFindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
    auto* comp_cls = rt.TryFindClass("UnityEngine", "Component", "UnityEngine.CoreModule");
    if (go_cls && comp_cls && rt.IsInstance(asset, go_cls) && rt.IsAssignable(comp_cls, expected_cls)) {
        if (il2cpp::Object* sys_type = rt.ClassTypeObject(expected_cls)) {
            std::array<void*, 1> args{sys_type};
            return rt.Call(asset, rt.FindBoundMethod(native::MethodId::GetComponent), args);
        }
    }
    return nullptr;
}

double ReadEntityFpField(il2cpp::Runtime* rt, il2cpp::Object* entity, std::string_view field) {
    if (!rt || !entity) return 0.0;
    auto* cls = rt->GetObjectClass(entity);
    if (!rt->HasField(cls, field)) return 0.0;
    return rt->GetField<FP>(entity, field).AsDouble();
}

std::string ReadManagedStringChecked(BattleHookBus& bus, il2cpp::Object* str, std::string_view tag) noexcept {
    auto* rt = bus.Runtime();
    if (!rt || !str) return {};
    try {
        return rt->ReadString(str);
    } catch (const std::exception& e) {
        bus.RecordError(tag, e.what());
    } catch (...) {
        bus.RecordError(tag, "unknown exception");
    }
    return {};
}

template <typename Fn>
void GuardTrampoline(BattleHookBus& bus, std::string_view tag, Fn&& fn) noexcept {
    try {
        fn();
    } catch (const std::exception& e) {
        bus.RecordError(tag, e.what());
    } catch (...) {
        bus.RecordError(tag, "unknown exception");
    }
}

}  // namespace

BattleHookBus& BattleHookBus::Instance() noexcept {
    static BattleHookBus instance;
    return instance;
}

void BattleHookBus::QueueHooks(il2cpp::Runtime& runtime) {
    if (installed_) return;
    runtime_ = &runtime;
    using native::HookId;
    QueueBinding(runtime, HookId::EntityApplyModifier, &HookApplyModifier, orig_apply_modifier_,
                 "Entity.ApplyModifier");
    QueueBinding(runtime, HookId::EntityOnCalculateDamage, &HookOnCalculateDamage, orig_on_calc_damage_,
                 "Entity.OnCalculateDamage");
    QueueBinding(runtime, HookId::EntitySetHpInternal, &HookSetHpInternal, orig_set_hp_internal_,
                 "Entity.SetHpInternal");
    QueueBinding(runtime, HookId::EntityGetMaxEs, &HookGetMaxEs, orig_get_max_es_,
                 "Entity.get_maxEs");
    QueueBinding(runtime, HookId::EntityUpdateHpRecovery, &HookUpdateHpRecovery, orig_update_hp_recovery_,
                 "Entity._UpdateHpRecovery");
    QueueBinding(runtime, HookId::EpControllerOnElementBreak, &HookOnElementBreak, orig_on_element_break_,
                 "Entity.EPController.OnElementBreak");
    QueueBinding(runtime, HookId::CharacterOnBorn, &HookCharacterOnBorn, orig_char_on_born_,
                 "Character.OnBorn");
    QueueBinding(runtime, HookId::EnemyOnBorn, &HookEnemyOnBorn, orig_enemy_on_born_,
                 "Enemy.OnBorn");
    QueueBinding(runtime, HookId::BasicSkillOnSkillStart, &HookSkillStart, orig_skill_start_,
                 "BasicSkill.OnSkillStart");
    QueueBinding(runtime, HookId::BasicSkillOnSkillEnd, &HookSkillEnd, orig_skill_end_,
                 "BasicSkill.OnSkillEnd");
    QueueBinding(runtime, HookId::ToggleSkillSetToggled, &HookToggleSkillSetToggled, orig_toggle_set_toggled_,
                 "ToggleSkill._SetToggledInternal");
    QueueBinding(runtime, HookId::BuffOnStart, &HookBuffOnStart, orig_buff_on_start_,
                 "Buff.OnStart");
    QueueBinding(runtime, HookId::BuffOnFinish, &HookBuffOnFinish, orig_buff_on_finish_,
                 "Buff.OnFinish");
    QueueBinding(runtime, HookId::BattleControllerOnTick, &HookBattleOnTick, orig_battle_on_tick_,
                 "BattleController.OnTick");
    QueueBinding(runtime, HookId::BattleFactoryCreateEnemy, &HookCreateEnemyKey, orig_create_enemy_key_,
                 "BattleFactory.CreateEnemy");
    QueueBinding(runtime, HookId::BattleFactoryCreateSkin, &HookCreateSkin, orig_create_skin_,
                 "BattleFactory.CreateSkin");
    QueueBinding(runtime, HookId::BuffDbTryGetTemplate, &HookTryGetTemplate, orig_try_get_template_,
                 "BuffDB.TryGetTemplate");
    QueueBinding(runtime, HookId::EnemyDbTryGetById, &HookTryGetEnemyById, orig_try_get_enemy_by_id_,
                 "EnemyDB.TryGet(string,int,out)");
    QueueBinding(runtime, HookId::EnemyDbTryGetByRef, &HookTryGetEnemyByRef, orig_try_get_enemy_by_ref_,
                 "EnemyDB.TryGet(EnemyDataDbReference,out)");
    QueueBinding(runtime, HookId::LuaNodeExecute, &HookLuaNodeExecute, orig_lua_node_execute_,
                 "Nodes.LuaNode.Execute");
    QueueBinding(runtime, HookId::AttributesGetValue, &HookAttributesGetValue, orig_attr_get_value_,
                 "Attributes.GetValue");
    QueueBinding(runtime, HookId::AttributesGetValueRoundToInt, &HookAttributesGetValueRoundToInt,
                 orig_attr_get_value_int_, "Attributes.GetValueRoundToInt");
    QueueBinding(runtime, HookId::BlockManagerGetBlockRadius, &HookBlockManagerGetBlockRadius,
                 orig_block_get_radius_, "BlockManager.GetBlockRadius");
    QueueBinding(runtime, HookId::EnemyCheckMotionModeBlockable, &HookEnemyCheckMotionModeBlockable,
                 orig_enemy_check_motion_block_, "Enemy._CheckMotionModeBlockable");
    QueueBinding(runtime, HookId::EntityFinishMe, &HookEntityFinishMe,
                 orig_entity_finish_me_, "Entity.FinishMe");
    QueueBinding(runtime, HookId::ProjectileOnBorn, &HookProjectileOnBorn,
                 orig_proj_on_born_, "Projectile.OnProjectileBorn");
    QueueBinding(runtime, HookId::ProjectileDealHitTarget, &HookProjectileDealHitTarget,
                 orig_proj_deal_hit_, "Projectile.DealHitTarget");
    QueueBinding(runtime, HookId::ProjectileOnHitTarget, &HookProjectileOnHitTarget,
                 orig_proj_on_hit_, "Projectile.OnHitTarget");
    QueueBinding(runtime, HookId::ProjectileOnStop, &HookProjectileOnStop,
                 orig_proj_on_stop_, "Projectile.OnProjectileStop");
    QueueBinding(runtime, HookId::ProjectileAuraEnter, &HookProjectileAuraEnter,
                 orig_proj_aura_enter_, "ProjectileAuraAbility._DoProjectileEnter");
    QueueBinding(runtime, HookId::ProjectileAuraExit, &HookProjectileAuraExit,
                 orig_proj_aura_exit_, "ProjectileAuraAbility._DoProjectileExit");
    QueueBinding(runtime, HookId::TileCheckBuildable, &HookTileCheckBuildable,
                 orig_tile_check_buildable_, "Tile.CheckBuildable");
    QueueBinding(runtime, HookId::TileVerifyOverlap, &HookTileVerifyOverlap,
                 orig_tile_verify_overlap_, "Tile.VerifyOverlap");
    QueueBinding(runtime, HookId::TileLocateCharacter, &HookTileLocateCharacter,
                 orig_tile_locate_character_, "Tile.LocateCharacter");
    QueueBinding(runtime, HookId::BuildConditionCanBuildOrOverlap, &HookBuildConditionCanBuildOrOverlap,
                 orig_bc_can_build_or_overlap_, "BuildCondition.CanBuildOrOverlap");
    QueueBinding(runtime, HookId::DeckCardCheckBuildable, &HookDeckCardCheckBuildable,
                 orig_card_check_buildable_, "Deck.Card.CheckBuildable");
    QueueBinding(runtime, HookId::TokenCardOnFetchDataFromPrefab, &HookTokenCardFetchDataFromPrefab,
                 orig_token_card_fetch_prefab_, "Deck.TokenCard.OnFetchDataFromPrefab");
    QueueBinding(runtime, HookId::ProjectileOnTick, &HookProjectileOnTick,
                 orig_proj_on_tick_, "Projectile.OnTick");
    QueueBinding(runtime, HookId::EnemyMoveByRoute, &HookEnemyMoveByRoute,
                 orig_enemy_move_by_route_, "Enemy._MoveByRoute");
    QueueBinding(runtime, HookId::EntityDoApplyModifier, &HookDoApplyModifier,
                 orig_do_apply_modifier_, "Entity.DoApplyModifier");
    QueueBinding(runtime, HookId::EntitySetEpInternal, &HookSetEpInternal,
                 orig_set_ep_internal_, "Entity.SetEpInternal");
    QueueBinding(runtime, HookId::EntitySetAllEpInternal, &HookSetAllEpInternal,
                 orig_set_all_ep_internal_, "Entity.SetAllEpInternal");
    QueueBinding(runtime, HookId::EntityGetEpRecoveryType, &HookEntityGetEpRecoveryType,
                 orig_get_ep_recovery_type_, "Entity.get_epRecoveryType");
    QueueBinding(runtime, HookId::EpControllerOnTick, &HookEpControllerOnTick,
                 orig_ep_on_tick_, "Entity.EPController.OnTick");
    QueueBinding(runtime, HookId::EpControllerReset, &HookEpControllerReset,
                 orig_ep_reset_, "Entity.EPController.Reset");
    QueueBinding(runtime, HookId::EpControllerOnFinish, &HookEpControllerOnFinish,
                 orig_ep_on_finish_, "Entity.EPController.OnFinish");
    QueueBinding(runtime, HookId::EpControllerReduceCooldown, &HookEpControllerReduceCooldown,
                 orig_ep_reduce_cooldown_, "Entity.EPController.ReduceEpBreakCooldownDuration");
    QueueBinding(runtime, HookId::EpControllerGetAbnormalFlagMask, &HookEpControllerGetAbnormalFlagMask,
                 orig_ep_abnormal_flag_mask_, "Entity.EPController.get_abnormalFlagMask");
    QueueBinding(runtime, HookId::BuffOnBeforeEpBreakFinish, &HookBuffOnBeforeEpBreakFinish,
                 orig_buff_on_before_ep_break_finish_, "Buff.OnBeforeEPBreakFinish");
    QueueBinding(runtime, HookId::BuffOnEpBreakFinish, &HookBuffOnEpBreakFinish,
                 orig_buff_on_ep_break_finish_, "Buff.OnEPBreakFinish");
    QueueBinding(runtime, HookId::EntityUpdateEpRecovery, &HookEntityUpdateEpRecovery,
                 orig_update_ep_recovery_, "Entity._UpdateEpRecovery");
    QueueBinding(runtime, HookId::EntityOnAttributeDirty, &HookEntityOnAttributeDirty,
                 orig_on_attr_dirty_, "Entity.OnAttributeDirty");
    QueueBinding(runtime, HookId::NodeIsTargetInEpBreakExecute, &HookNodeIsTargetInEpBreakExecute,
                 orig_node_is_in_ep_break_, "Nodes.IsTargetInEPBreakRecovery.Execute");
    QueueBinding(runtime, HookId::NodeFilterEpBreakTypeExecute, &HookNodeFilterEpBreakTypeExecute,
                 orig_node_filter_ep_type_, "Nodes.FilterEPBreakRecoveryType.Execute");
    QueueBinding(runtime, HookId::NodeAssignEpBreakRecoveryToBbExecute,
                 &HookNodeAssignEpBreakRecoveryToBbExecute, orig_node_assign_ep_break_to_bb_,
                 "Nodes.AssignEPBreakRecoveryToBB.Execute");
    QueueBinding(runtime, HookId::EntityGetMinEpRatio, &HookEntityGetMinEpRatio,
                 orig_get_min_ep_ratio_, "Entity.get_minEpRatio");
    QueueBinding(runtime, HookId::EntityGetEpIsFull, &HookEntityGetEpIsFull,
                 orig_get_ep_is_full_, "Entity.get_epIsFull");
    QueueBinding(runtime, HookId::EntityGetIsEpFreeAll, &HookEntityGetIsEpFreeAll,
                 orig_get_is_ep_free_all_, "Entity.get_isEPFreeAll");
    QueueBinding(runtime, HookId::EntityGetIsInEpBreakRecovery, &HookEntityGetIsInEpBreakRecovery,
                 orig_get_is_in_ep_break_, "Entity.get_isInEpBreakRecovery");
    QueueBinding(runtime, HookId::NodeCheckTargetEpIsFullExecute, &HookNodeCheckTargetEpIsFullExecute,
                 orig_node_check_ep_full_, "Nodes.CheckTargetEpIsFull.Execute");
    QueueBinding(runtime, HookId::NodeFilterByTargetEpRatioExecute, &HookNodeFilterByTargetEpRatioExecute,
                 orig_node_filter_ep_ratio_, "Nodes.FilterByTargetEpRatio.Execute");
    QueueBinding(runtime, HookId::FilterUtilEpMinAscHpRatioAsc, &HookFilterUtilEpMinAscHpRatioAsc,
                 orig_filter_ep_min_hp_first_, "FilterUtil._Filter_EpMinAscHpRatioAscFirstNotAllFull");
    QueueBinding(runtime, HookId::FilterUtilHpRatioAscEpMinAsc, &HookFilterUtilHpRatioAscEpMinAsc,
                 orig_filter_hp_first_ep_min_, "FilterUtil._Filter_HpRatioAscEpMinAscFirstNotAllFull");
    QueueBinding(runtime, HookId::FilterUtilPreferNotInEpBreak, &HookFilterUtilPreferNotInEpBreak,
                 orig_filter_prefer_not_in_ep_break_, "FilterUtil._Filter_PreferNotInEpBreakAndHatredDes");
    QueueBinding(runtime, HookId::FilterUtilPreferInEpBreakAndMinEp, &HookFilterUtilPreferInEpBreakAndMinEp,
                 orig_filter_prefer_in_ep_break_, "FilterUtil._Filter_PreferInEpBreakAndMinEpThenHatredDes");
    QueueBinding(runtime, HookId::FilterIsInEpBreakRecoveryValidate, &HookFilterIsInEpBreakRecoveryValidate,
                 orig_validator_ep_break_, "FilterIsInEpBreakRecoveryValidator.Validate");
    QueueBinding(runtime, HookId::HudUnitEpSliderUpdatePlugin, &HookHudUnitEpSliderUpdatePlugin,
                 orig_hud_ep_update_plugin_, "UIHudUnitEpSlider.UpdatePlugin");
    QueueBinding(runtime, HookId::HudUnitEpSliderOnAppliedModifier, &HookHudUnitEpSliderOnAppliedModifier,
                 orig_hud_ep_on_applied_modifier_, "UIHudUnitEpSlider._OnAppliedModifier");
    QueueBinding(runtime, HookId::HudUnitEpSliderOnElementBreak, &HookHudUnitEpSliderOnElementBreak,
                 orig_hud_ep_on_element_break_, "UIHudUnitEpSlider._OnElementBreak");
    QueueBinding(runtime, HookId::GiantBossInfoPanelUpdateEp, &HookGiantBossUpdateEp,
                 orig_giant_boss_update_ep_, "UIEnemyGiantBossInfoPanel._UpdateEp");
    QueueBinding(runtime, HookId::GiantBossInfoPanelOnElementBreak, &HookGiantBossOnElementBreak,
                 orig_giant_boss_on_element_break_, "UIEnemyGiantBossInfoPanel._OnElementBreak");
    QueueBinding(runtime, HookId::AbilityStandardOnSpellStart, &HookAbilityStandardOnSpellStart,
                 orig_ability_on_spell_start_, "AbilityStandard.OnSpellStart");
    QueueBinding(runtime, HookId::BattleControllerCreateSkill, &HookCreateSkill,
                 orig_create_skill_, "BattleController.CreateSkill");
    QueueBinding(runtime, HookId::AbResourceLoad, &HookAbResourceLoad,
                 orig_ab_load_, "ABResourceManager.Load");
    QueueBinding(runtime, HookId::AbResourceCheckExists, &HookAbResourceCheckExists,
                 orig_ab_check_exists_, "ABResourceManager.CheckExists");
    QueueBinding(runtime, HookId::AbResourceTryLoad, &HookAbResourceTryLoad,
                 orig_ab_try_load_, "ABResourceManager.TryLoad");
    QueueBinding(runtime, HookId::AbResourceLoadAsync, &HookAbResourceLoadAsync,
                 orig_ab_load_async_, "ABResourceManager.LoadAsync(string)");
    QueueAddress(
        runtime.ResolveGenericHookAddress("Assembly-CSharp", "Torappu.Resource.AB.ABResourceManager",
                                          "Load", 1, "UnityEngine.CoreModule", "UnityEngine", "Object"),
        &HookAbResourceLoadGeneric, orig_ab_load_generic_, "ABResourceManager.Load<T>(string)");
    QueueAddress(
        runtime.ResolveGenericHookAddress("Assembly-CSharp", "Torappu.Resource.AB.ABResourceManager",
                                          "LoadAsync", 1, "UnityEngine.CoreModule", "UnityEngine", "Object"),
        &HookAbResourceLoadAsyncGeneric, orig_ab_load_async_generic_,
        "ABResourceManager.LoadAsync<T>(string)");
    QueueAddress(
        runtime.ResolveGenericHookAddress("Assembly-CSharp", "Torappu.Resource.AB.ABResourceManager",
                                          "TryLoad", 2, "UnityEngine.CoreModule", "UnityEngine", "Object"),
        &HookAbResourceTryLoadGeneric, orig_ab_try_load_generic_,
        "ABResourceManager.TryLoad<T>(string,out T)");
    QueueBinding(runtime, HookId::ResourceRouterGetEnemyPathHook, &HookResourceRouterGetEnemyPath,
                 orig_router_get_enemy_path_, "ResourceRouter.GetEnemyPath");
    QueueBinding(runtime, HookId::ArtCollectionGetAvatarByData, &HookArtCollectionGetAvatarByData,
                 orig_art_get_avatar_data_, "ArtCollection.GetAvatar(BattleCharacterData)");
    QueueBinding(runtime, HookId::ArtCollectionGetAvatarById, &HookArtCollectionGetAvatarById,
                 orig_art_get_avatar_id_, "ArtCollection.GetAvatar(string)");
    QueueBinding(runtime, HookId::ArtCollectionGetSkillIcon, &HookArtCollectionGetSkillIcon,
                 orig_art_get_skill_icon_, "ArtCollection.GetSkillIcon");
    QueueBinding(runtime, HookId::ArtCollectionGetIllust, &HookArtCollectionGetIllust,
                 orig_art_get_illust_, "ArtCollection.GetIllust");
    QueueBinding(runtime, HookId::ArtCollectionGetEnemyIcon, &HookArtCollectionGetEnemyIcon,
                 orig_art_get_enemy_icon_, "ArtCollection.GetEnemyIcon");
    QueueBinding(runtime, HookId::ArtCollectionGetEnemyBossHpIcon, &HookArtCollectionGetEnemyBossHpIcon,
                 orig_art_get_enemy_boss_hp_icon_, "ArtCollection.GetEnemyBossHpIcon");
    QueueBinding(runtime, HookId::MapInit, &HookMapInit, orig_map_init_, "Map.Init");
    QueueBinding(runtime, HookId::BattleLoggerLogEpModifier, &HookBattleLoggerLogEpModifier,
                 orig_logger_log_ep_mod_, "BattleLogger.LogEpModifier");
    QueueBinding(runtime, HookId::BattleLoggerLogEpBreakModifier, &HookBattleLoggerLogEpBreakModifier,
                 orig_logger_log_ep_break_, "BattleLogger.LogEpBreakModifier");
    QueueBinding(runtime, HookId::AutoChessVersionProviderTryGetCurrentVersionId,
                 &HookAutoChessTryGetCurrentVersionId, orig_autochess_try_get_version_id_,
                 "AutoChessActivityVersionProvider.TryGetCurrentVersionId");
    QueueBinding(runtime, HookId::AutoChessBridgeRequestFriendSimpleDatas,
                 &HookAutoChessRequestFriendSimpleDatas, orig_autochess_request_friends_,
                 "AutoChessDataBridgeMultiPlayer._RequestFriendSimpleDatas");
    QueueBinding(runtime, HookId::UiButtonLinkCheckClickFunc,
                 &HookUiButtonLinkCheckClickFunc, orig_ui_button_link_check_click_,
                 "UIButtonLink.CheckClickFunc");
    QueueBinding(runtime, HookId::CooperateGameModeCheckEnemyCanExit,
                 &HookCooperateCheckEnemyCanExit, orig_coop_check_enemy_can_exit_,
                 "CooperateGameMode.CheckEnemyCanExit");
    QueueBinding(runtime, HookId::MultiplayerBattlePhaseEnter,
                 &HookMultiplayerBattlePhaseEnter, orig_coop_battle_phase_enter_,
                 "Multiplayer.BattlePhase.Enter");
    QueueBinding(runtime, HookId::UiSyncDataUtilCheckCrossDaysAndResync,
                 &HookUiSyncDataCheckCrossDays, orig_ui_sync_cross_days_,
                 "UISyncDataUtil.CheckCrossDaysAndResync");
    QueueBinding(runtime, HookId::ActMultiV3UtilCheckHasUnlockEnabledEmoticonTheme,
                 &HookActMultiV3CheckEmoticonTheme, orig_act_multi_v3_emoticon_,
                 "ActMultiV3Util.CheckHasUnlockEnabledEmoticonTheme");
    QueueBinding(runtime, HookId::UiCooperateBattleMenuSystemPanelOnBattleFinishSend,
                 &HookCooperateOnBattleFinishSend, orig_coop_on_battle_finish_send_,
                 "UICooperateBattleMenuSystemPanel._OnBattleFinishSend");
    QueueBinding(runtime, HookId::BattleCostManagerGetCostStatus,
                 &HookBattleCostGetCostStatus, orig_cost_get_status_,
                 "BattleCostManager.GetCostStatus");
    QueueBinding(runtime, HookId::BattleCostManagerGetCostTimer,
                 &HookBattleCostGetCostTimer, orig_cost_get_timer_,
                 "BattleCostManager.GetCostTimer");
    QueueBinding(runtime, HookId::BattleCostManagerUpdateCost,
                 &HookBattleCostUpdateCost, orig_cost_update_,
                 "BattleCostManager.UpdateCost");
    QueueBinding(runtime, HookId::BattleCostManagerInitCostForSide,
                 &HookBattleCostInitForSide, orig_cost_init_for_side_,
                 "BattleCostManager.InitCostForSide");
    QueueBinding(runtime, HookId::BattleControllerGetNumCharacterLimitHook,
                 &HookBattleControllerGetNumCharacterLimit, orig_bc_get_num_char_limit_,
                 "BattleController.GetNumCharacterLimit");
    QueueBinding(runtime, HookId::BattleControllerSetNumCharacterLimitHook,
                 &HookBattleControllerSetNumCharacterLimit, orig_bc_set_num_char_limit_,
                 "BattleController._SetNumCharacterLimit");
    QueueBinding(runtime, HookId::BattleControllerGetRemainingCharacterCntHook,
                 &HookBattleControllerGetRemainingCharacterCnt, orig_bc_get_remaining_char_cnt_,
                 "BattleController.GetRemainingAvailableCharacterCnt");
    QueueBinding(runtime, HookId::CooperateUiPluginSwitchOutBattleStart,
                 &HookCooperateSwitchOutBattleStart, orig_coop_switch_out_battle_start_,
                 "CooperateUIPlugin.SwitchOutFromUICooperateBattleStartState");
    QueueBinding(runtime, HookId::CooperateUiPluginOnBeforeFirstWave,
                 &HookCooperateOnBeforeFirstWave, orig_coop_on_before_first_wave_,
                 "CooperateUIPlugin._OnBeforeFirstWave");
    QueueBinding(runtime, HookId::CooperateShowIdentityBuffStateOnInit,
                 &HookCooperateShowIdentityOnInit, orig_coop_show_identity_on_init_,
                 "UICooperateShowIdentityBuffState.OnInit");
    QueueBinding(runtime, HookId::CooperateShowIdentityBuffStateOnEnter,
                 &HookCooperateShowIdentityOnEnter, orig_coop_show_identity_on_enter_,
                 "UICooperateShowIdentityBuffState.OnEnter");
    QueueBinding(runtime, HookId::CooperateBattleTopBarOnGameReady,
                 &HookCooperateTopBarOnGameReady, orig_coop_topbar_on_game_ready_,
                 "UICooperateBattleTopBar.OnGameReady");
    installed_ = true;
}

void BattleHookBus::AddListener(IBattleHookListener* listener, int priority) {
    if (!listener) return;
    RemoveListener(listener);
    listeners_.push_back(Entry{priority, listener});
    std::stable_sort(listeners_.begin(), listeners_.end(),
                     [](const Entry& a, const Entry& b) { return a.priority < b.priority; });
}

void BattleHookBus::RemoveListener(IBattleHookListener* listener) {
    listeners_.erase(
        std::remove_if(listeners_.begin(), listeners_.end(),
                       [listener](const Entry& e) { return e.listener == listener; }),
        listeners_.end());
}

void BattleHookBus::ResetAllListeners(il2cpp::Runtime* rt) noexcept {
    const auto copy = listeners_;
    for (auto it = copy.rbegin(); it != copy.rend(); ++it) {
        it->listener->OnBattleReset(rt);
    }
    context_tags_.clear();
    errors_.clear();
}

void BattleHookBus::ShutdownAllListeners(il2cpp::Runtime* rt) noexcept {
    const auto copy = listeners_;
    for (auto it = copy.rbegin(); it != copy.rend(); ++it) {
        it->listener->OnEngineShutdown(rt);
    }
    context_tags_.clear();
    errors_.clear();
}

void BattleHookBus::RecordError(std::string_view tag, std::string_view message) {
    if (errors_.size() < 256) {
        errors_.push_back("[" + std::string(tag) + "] " + std::string(message));
    }
}

bool BattleHookBus::InvokeApplyModifier(il2cpp::Object* target, Modifier& mod, bool force) const {
    if (!target || !installed_) return false;
    return HookApplyModifier(target, &mod, force, nullptr);
}

bool BattleHookBus::InvokeOriginalEnemyDbTryGetById(il2cpp::Object* enemy_db, il2cpp::Object* id_str,
                                                    std::int32_t level, il2cpp::Object** out_data) const {
    if (!orig_try_get_enemy_by_id_ || !enemy_db || !id_str || !out_data) return false;
    return orig_try_get_enemy_by_id_(enemy_db, id_str, level, out_data, nullptr);
}

bool BattleHookBus::InvokeSetHpInternal(il2cpp::Object* entity, FP value, bool force, bool no_source,
                                        bool skip_reborn) const {
    if (!entity || !installed_) return false;
    return HookSetHpInternal(entity, value, force, no_source, skip_reborn, nullptr);
}

bool BattleHookBus::InvokeOriginalSetEpInternal(il2cpp::Object* entity, FP value, bool force,
                                                std::int32_t cur_type) const {
    if (!entity || !orig_set_ep_internal_) return false;
    return orig_set_ep_internal_(entity, value, force, cur_type, nullptr);
}

bool BattleHookBus::InvokeOriginalIsEpFreeAll(il2cpp::Object* entity) const {
    if (!entity || !orig_get_is_ep_free_all_) return false;
    return orig_get_is_ep_free_all_(entity, nullptr);
}

bool BattleHookBus::InvokeOriginalIsInEpBreakRecovery(il2cpp::Object* entity) const {
    if (!entity || !orig_get_is_in_ep_break_) return false;
    return orig_get_is_in_ep_break_(entity, nullptr);
}

std::int32_t BattleHookBus::InvokeOriginalGetEpRecoveryType(il2cpp::Object* entity) const {
    if (!entity || !orig_get_ep_recovery_type_) return 0;
    return orig_get_ep_recovery_type_(entity, nullptr);
}

void BattleHookBus::NotifyElementBreak(il2cpp::Object* ep_controller, std::int32_t element_type,
                                       bool was_in_break_recovery) const {
    auto& bus = Instance();
    if (!bus.trace_active_ && !bus.custom_active_ && !bus.ep_system_active_) return;
    bus.DispatchListeners("NotifyElementBreak", [&](IBattleHookListener* l) {
        l->OnElementBreak(ep_controller, element_type, was_in_break_recovery);
    });
}

void BattleHookBus::NotifyElementBreakEnd(il2cpp::Object* ep_controller,
                                          std::int32_t element_type) const {
    auto& bus = Instance();
    if (!bus.trace_active_ && !bus.custom_active_ && !bus.ep_system_active_) return;
    bus.DispatchListeners("NotifyElementBreakEnd", [&](IBattleHookListener* l) {
        l->OnElementBreakEnd(ep_controller, element_type);
    });
}

il2cpp::Object* BattleHookBus::TryResolveCustomAsset(il2cpp::Object* managed_path) const {
    auto& bus = Instance();
    if (!bus.custom_active_ || !bus.runtime_ || !managed_path || bus.listeners_.empty()) {
        return nullptr;
    }
    const std::string path_str = ReadManagedStringChecked(bus, managed_path, "TryResolveCustomAsset");
    if (path_str.empty()) return nullptr;
    return bus.DispatchFirstNonNull<il2cpp::Object*>(
        "OnResolveCustomAsset",
        [&](IBattleHookListener* l) { return l->OnResolveCustomAsset(path_str); });
}

// ============================================================================
// MinHook Trampoline Implementations (Reentrancy-Safe, Exception-Guarded)
// ============================================================================

bool BattleHookBus::HookApplyModifier(il2cpp::Object* self, Modifier* mod, bool force,
                                      const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_apply_modifier_) return false;
    if (bus.listeners_.empty() || (!bus.trace_active_ && !bus.custom_active_ && !bus.ep_system_active_)) {
        return bus.orig_apply_modifier_(self, mod, force, m);
    }

    const std::uint32_t depth = bus.apply_modifier_depth_;
    DepthGuard guard(bus.apply_modifier_depth_);

    ApplyModifierContext ctx{};
    ctx.target = self;
    ctx.modifier = mod;
    ctx.force = force;
    ctx.depth = depth;
    if (mod) ctx.pre_delta_type = mod->delta_type;
    GuardTrampoline(bus, "ApplyModifier.ReadBefore", [&] {
        ctx.target_hp_before = ReadEntityFpField(bus.runtime_, self, "m_hp");
        ctx.target_es_before = ReadEntityFpField(bus.runtime_, self, "m_es");
    });

    bus.DispatchListeners("OnBeforeApplyModifier", [&](IBattleHookListener* l) {
        l->OnBeforeApplyModifier(ctx);
    });
    if (mod) ctx.pre_delta_type = mod->delta_type;

    ctx.applied = bus.orig_apply_modifier_(self, mod, force, m);

    bus.DispatchListeners("OnAfterApplyModifier", [&](IBattleHookListener* l) {
        l->OnAfterApplyModifier(ctx);
    });
    return ctx.applied;
}

void BattleHookBus::HookOnCalculateDamage(il2cpp::Object* self, il2cpp::Object* target, AttackInfo* info,
                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_on_calc_damage_) {
        bus.orig_on_calc_damage_(self, target, info, m);
    }
    if (!bus.custom_active_ || !info) return;
    bus.DispatchListeners("OnAfterCalculateDamage", [&](IBattleHookListener* l) {
        l->OnAfterCalculateDamage(self, target, info);
    });
}

bool BattleHookBus::HookSetHpInternal(il2cpp::Object* self, FP value, bool force, bool no_source,
                                      bool skip_reborn, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_set_hp_internal_) return false;
    if (bus.listeners_.empty() || (!bus.trace_active_ && !bus.custom_active_)) {
        return bus.orig_set_hp_internal_(self, value, force, no_source, skip_reborn, m);
    }

    const std::uint32_t depth = bus.set_hp_depth_;
    DepthGuard guard(bus.set_hp_depth_);
    bus.DispatchListeners("OnBeforeSetHp", [&](IBattleHookListener* l) {
        l->OnBeforeSetHp(self, value, force, no_source, skip_reborn, depth);
    });
    return bus.orig_set_hp_internal_(self, value, force, no_source, skip_reborn, m);
}

FP BattleHookBus::HookGetMaxEs(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_) {
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<FP>>(
                "OnQueryMaxEs", [&](IBattleHookListener* l) {
                    std::optional<FP> out;
                    l->OnQueryMaxEs(self, out);
                    return out;
                })) {
            return *overridden;
        }
    }
    return bus.orig_get_max_es_ ? bus.orig_get_max_es_(self, m) : FP::Zero();
}

void BattleHookBus::HookUpdateHpRecovery(il2cpp::Object* self, FP delta_time, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_update_hp_recovery_) return;
    if (!bus.trace_active_ || bus.listeners_.empty()) {
        bus.orig_update_hp_recovery_(self, delta_time, m);
        return;
    }
    double hp_before = 0.0;
    GuardTrampoline(bus, "UpdateHpRecovery.Before", [&] {
        hp_before = ReadEntityFpField(bus.runtime_, self, "m_hp");
    });
    bus.orig_update_hp_recovery_(self, delta_time, m);
    double hp_after = hp_before;
    GuardTrampoline(bus, "UpdateHpRecovery.After", [&] {
        hp_after = ReadEntityFpField(bus.runtime_, self, "m_hp");
    });
    if (hp_after > hp_before) {
        bus.DispatchListeners("OnHpRecovery", [&](IBattleHookListener* l) {
            l->OnHpRecovery(self, hp_before, hp_after);
        });
    }
}

void BattleHookBus::HookOnElementBreak(il2cpp::Object* self, std::int32_t cur_ep_type,
                                       const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_on_element_break_) return;
    bool was_in_break = false;
    bool handled = false;
    if (bus.ep_system_active_ && self) {
        handled = bus.DispatchUntilHandled("OnOverrideElementBreak", [&](IBattleHookListener* l) {
            return l->OnOverrideElementBreak(self, cur_ep_type, was_in_break);
        });
    }
    if (!handled) {
        if ((bus.trace_active_ || bus.custom_active_ || bus.ep_system_active_) && bus.runtime_ && self) {
            GuardTrampoline(bus, "OnElementBreak.ReadState", [&] {
                was_in_break = bus.runtime_->GetField<bool>(self, "m_isInBreakRecovery");
            });
        }
        bus.orig_on_element_break_(self, cur_ep_type, m);
    }
    if (!bus.trace_active_ && !bus.custom_active_ && !bus.ep_system_active_) return;
    bus.DispatchListeners("OnElementBreak", [&](IBattleHookListener* l) {
        l->OnElementBreak(self, cur_ep_type, was_in_break);
    });
}

void BattleHookBus::HookCharacterOnBorn(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_char_on_born_) bus.orig_char_on_born_(self, m);
    if (!bus.custom_active_ && !bus.map_director_active_) return;
    bus.DispatchListeners("OnCharacterBorn", [&](IBattleHookListener* l) { l->OnCharacterBorn(self); });
}

void BattleHookBus::HookEnemyOnBorn(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_enemy_on_born_) bus.orig_enemy_on_born_(self, m);
    if (!bus.custom_active_ && !bus.map_director_active_) return;
    bus.DispatchListeners("OnEnemyBorn", [&](IBattleHookListener* l) { l->OnEnemyBorn(self); });
}

void BattleHookBus::HookSkillStart(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_skill_start_) bus.orig_skill_start_(self, m);
    if (!bus.custom_active_ && !bus.trace_active_) return;
    bus.DispatchListeners("OnSkillStart", [&](IBattleHookListener* l) { l->OnSkillStart(self); });
}

void BattleHookBus::HookSkillEnd(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_skill_end_) bus.orig_skill_end_(self, m);
    if (!bus.custom_active_ && !bus.trace_active_) return;
    bus.DispatchListeners("OnSkillEnd", [&](IBattleHookListener* l) { l->OnSkillEnd(self); });
}

void BattleHookBus::HookBuffOnStart(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_buff_on_start_) bus.orig_buff_on_start_(self, m);
    if (!bus.trace_active_ && !bus.custom_active_) return;
    bus.DispatchListeners("OnBuffStart", [&](IBattleHookListener* l) { l->OnBuffStart(self); });
}

bool BattleHookBus::HookBuffOnFinish(il2cpp::Object* self, bool immediately, const il2cpp::Method* m) {
    auto& bus = Instance();
    const bool ret = bus.orig_buff_on_finish_ ? bus.orig_buff_on_finish_(self, immediately, m) : false;
    if (!bus.trace_active_ && !bus.custom_active_) return ret;
    bus.DispatchListeners("OnBuffFinish", [&](IBattleHookListener* l) {
        l->OnBuffFinish(self, immediately);
    });
    return ret;
}

void BattleHookBus::HookBattleOnTick(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_battle_on_tick_) bus.orig_battle_on_tick_(self, m);
    if (!bus.custom_active_ && !bus.trace_active_ && !bus.map_director_active_) return;
    bus.DispatchListeners("OnBattleTick", [&](IBattleHookListener* l) { l->OnBattleTick(self); });
}

il2cpp::Object* BattleHookBus::HookCreateEnemyKey(il2cpp::Object* self, il2cpp::Object* key,
                                                  const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && key && !bus.listeners_.empty()) {
        const std::string key_str = ReadManagedStringChecked(bus, key, "CreateEnemyKey");
        if (!key_str.empty()) {
            if (auto routed = bus.DispatchFirstNonNull<std::optional<std::string>>(
                    "CreateEnemyKey",
                    [&](IBattleHookListener* l) { return l->OnResolveEnemyPrefabKey(key_str); },
                    /*snapshot=*/true)) {
                GuardTrampoline(bus, "CreateEnemyKey.NewString", [&] {
                    key = bus.runtime_->NewString(*routed);
                });
            }
        }
    }
    return bus.orig_create_enemy_key_ ? bus.orig_create_enemy_key_(self, key, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookCreateSkin(il2cpp::Object* self, std::int32_t skin_type,
                                              il2cpp::Object* skin_id, il2cpp::Object* char_id,
                                              il2cpp::Object* tmp_id, const il2cpp::Method* m) {
    auto& bus = Instance();
    std::string orig_unit_id;
    if (bus.custom_active_ && bus.runtime_ && !bus.listeners_.empty()) {
        if (char_id) {
            orig_unit_id = ReadManagedStringChecked(bus, char_id, "CreateSkin.ReadCharId");
        }
        const auto resolve_str = [&](il2cpp::Object*& s_obj) {
            if (!s_obj) return;
            const std::string s = ReadManagedStringChecked(bus, s_obj, "CreateSkin.ReadArg");
            if (s.empty()) return;
            if (auto routed = bus.DispatchFirstNonNull<std::optional<std::string>>(
                    "CreateSkin",
                    [&](IBattleHookListener* l) { return l->OnResolveSkinKey(s); },
                    /*snapshot=*/true)) {
                GuardTrampoline(bus, "CreateSkin.NewString", [&] {
                    s_obj = bus.runtime_->NewString(*routed);
                });
            }
        };
        resolve_str(char_id);
        resolve_str(tmp_id);
    }
    il2cpp::Object* anim =
        bus.orig_create_skin_ ? bus.orig_create_skin_(self, skin_type, skin_id, char_id, tmp_id, m) : nullptr;
    if (anim && !orig_unit_id.empty()) {
        bus.DispatchListeners(
            "PostCreateSkin",
            [&](IBattleHookListener* l) { l->OnPostCreateSkin(orig_unit_id, anim); },
            /*snapshot=*/true);
    }
    return anim;
}

bool BattleHookBus::HookTryGetTemplate(il2cpp::Object* self, il2cpp::Object* key,
                                       il2cpp::Object** out_t, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && key && out_t && !bus.listeners_.empty()) {
        const std::string key_str = ReadManagedStringChecked(bus, key, "TryGetTemplate");
        if (!key_str.empty() &&
            bus.DispatchUntilHandled(
                "TryGetTemplate",
                [&](IBattleHookListener* l) { return l->OnTryGetBuffTemplate(key_str, out_t); },
                /*snapshot=*/true)) {
            return true;
        }
    }
    return bus.orig_try_get_template_ ? bus.orig_try_get_template_(self, key, out_t, m) : false;
}

bool BattleHookBus::HookTryGetEnemyById(il2cpp::Object* self, il2cpp::Object* id, std::int32_t level,
                                        il2cpp::Object** out_data, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && id && out_data && !bus.listeners_.empty()) {
        const std::string id_str = ReadManagedStringChecked(bus, id, "TryGetEnemyById");
        if (!id_str.empty() &&
            bus.DispatchUntilHandled(
                "TryGetEnemyById",
                [&](IBattleHookListener* l) { return l->OnTryGetEnemyData(id_str, level, out_data); },
                /*snapshot=*/true)) {
            return true;
        }
    }
    return bus.orig_try_get_enemy_by_id_ ? bus.orig_try_get_enemy_by_id_(self, id, level, out_data, m) : false;
}

bool BattleHookBus::HookTryGetEnemyByRef(il2cpp::Object* self, il2cpp::Object* db_ref,
                                         il2cpp::Object** out_data, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && db_ref && out_data && !bus.listeners_.empty()) {
        std::string id_str;
        std::int32_t level = 0;
        GuardTrampoline(bus, "TryGetEnemyByRef.ReadRef", [&] {
            auto* id_obj = bus.runtime_->GetField<il2cpp::Object*>(db_ref, "id");
            level = bus.runtime_->GetField<std::int32_t>(db_ref, "level");
            if (id_obj) id_str = bus.runtime_->ReadString(id_obj);
        });
        if (!id_str.empty() &&
            bus.DispatchUntilHandled(
                "TryGetEnemyByRef",
                [&](IBattleHookListener* l) { return l->OnTryGetEnemyData(id_str, level, out_data); },
                /*snapshot=*/true)) {
            return true;
        }
    }
    return bus.orig_try_get_enemy_by_ref_ ? bus.orig_try_get_enemy_by_ref_(self, db_ref, out_data, m) : false;
}

bool BattleHookBus::HookLuaNodeExecute(il2cpp::Object* self, il2cpp::Object* bb, std::int32_t source_type,
                                       ContextSnapshot* snapshot, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && self && !bus.listeners_.empty()) {
        std::string action_name;
        GuardTrampoline(bus, "LuaNodeExecute.ReadName", [&] {
            if (auto* name_obj = bus.runtime_->GetField<il2cpp::Object*>(self, "_luaActionName")) {
                action_name = bus.runtime_->ReadString(name_obj);
            }
        });
        if (!action_name.empty()) {
            bool ok = true;
            if (bus.DispatchUntilHandled(
                    "LuaNodeExecute",
                    [&](IBattleHookListener* l) {
                        bool handled = false;
                        ok = l->OnLuaNodeExecute(action_name, bb, source_type, snapshot, handled);
                        return handled;
                    },
                    /*snapshot=*/true)) {
                return ok;
            }
        }
    }
    return bus.orig_lua_node_execute_ ? bus.orig_lua_node_execute_(self, bb, source_type, snapshot, m) : true;
}

FP BattleHookBus::HookAttributesGetValue(il2cpp::Object* self, std::int32_t attr_type,
                                         const il2cpp::Method* m) {
    auto& bus = Instance();
    const FP base_val = bus.orig_attr_get_value_ ? bus.orig_attr_get_value_(self, attr_type, m) : FP::Zero();
    if (!bus.attr_override_active_ || !bus.custom_active_ || !self) return base_val;

    if (auto overridden = bus.DispatchFirstNonNull<std::optional<FP>>(
            "Attributes.GetValue", [&](IBattleHookListener* l) {
                std::optional<FP> out;
                l->OnOverrideAttributeValue(self, attr_type, base_val, out);
                return out;
            })) {
        return *overridden;
    }
    return base_val;
}

std::int32_t BattleHookBus::HookAttributesGetValueRoundToInt(il2cpp::Object* self, std::int32_t attr_type,
                                                             const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.attr_override_active_ && bus.custom_active_ && self && bus.orig_attr_get_value_) {
        const FP base_val = bus.orig_attr_get_value_(self, attr_type, nullptr);
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<FP>>(
                "Attributes.GetValueRoundToInt", [&](IBattleHookListener* l) {
                    std::optional<FP> out;
                    l->OnOverrideAttributeValue(self, attr_type, base_val, out);
                    return out;
                })) {
            return static_cast<std::int32_t>(std::lrint(overridden->AsDouble()));
        }
    }
    return bus.orig_attr_get_value_int_ ? bus.orig_attr_get_value_int_(self, attr_type, m) : 0;
}

float BattleHookBus::HookBlockManagerGetBlockRadius(il2cpp::Object* self, il2cpp::Object* blocker,
                                                    const il2cpp::Method* m) {
    auto& bus = Instance();
    const float base_r = bus.orig_block_get_radius_ ? bus.orig_block_get_radius_(self, blocker, m) : 0.7071f;
    if (!bus.block_override_active_ || !bus.custom_active_ || !blocker) return base_r;
    if (auto overridden = bus.DispatchFirstNonNull<std::optional<float>>(
            "BlockManager.GetBlockRadius", [&](IBattleHookListener* l) {
                std::optional<float> out;
                l->OnOverrideBlockRadius(self, blocker, base_r, out);
                return out;
            })) {
        return *overridden;
    }
    return base_r;
}

bool BattleHookBus::HookEnemyCheckMotionModeBlockable(il2cpp::Object* self, il2cpp::Object* blocker,
                                                      const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.block_override_active_ && bus.custom_active_ && self && blocker) {
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
                "Enemy._CheckMotionModeBlockable", [&](IBattleHookListener* l) {
                    std::optional<bool> out;
                    l->OnOverrideMotionModeBlockable(self, blocker, out);
                    return out;
                })) {
            return *overridden;
        }
    }
    return bus.orig_enemy_check_motion_block_ ? bus.orig_enemy_check_motion_block_(self, blocker, m) : false;
}

void BattleHookBus::HookEntityFinishMe(il2cpp::Object* self, std::int32_t reason,
                                       const il2cpp::Method* m) {
    auto& bus = Instance();
    if ((bus.custom_active_ || bus.ep_system_active_ || bus.map_director_active_) && self) {
        bus.DispatchListeners("EntityFinishMe", [&](IBattleHookListener* l) {
            l->OnEntityFinish(self, reason);
        });
    }
    if (bus.orig_entity_finish_me_) bus.orig_entity_finish_me_(self, reason, m);
}

void BattleHookBus::HookProjectileOnBorn(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_proj_on_born_) bus.orig_proj_on_born_(self, m);
    if (!bus.custom_active_ || !self) return;
    bus.DispatchListeners("ProjectileOnBorn", [&](IBattleHookListener* l) { l->OnProjectileBorn(self); });
}

bool BattleHookBus::HookProjectileDealHitTarget(il2cpp::Object* self, il2cpp::Object* target, bool force,
                                                const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self) {
        if (bus.DispatchUntilHandled("ProjectileDealHitTarget", [&](IBattleHookListener* l) {
                return l->OnBeforeProjectileDealHitTarget(self, target);
            })) {
            return false;
        }
    }
    return bus.orig_proj_deal_hit_ ? bus.orig_proj_deal_hit_(self, target, force, m) : false;
}

void BattleHookBus::HookProjectileOnHitTarget(il2cpp::Object* self, il2cpp::Object* target,
                                              const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_proj_on_hit_) bus.orig_proj_on_hit_(self, target, m);
    if (!bus.custom_active_ || !self) return;
    bus.DispatchListeners("ProjectileOnHitTarget", [&](IBattleHookListener* l) {
        l->OnProjectileHitTarget(self, target);
    });
}

void BattleHookBus::HookProjectileOnStop(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self) {
        bus.DispatchListeners("ProjectileOnStop", [&](IBattleHookListener* l) {
            l->OnProjectileStop(self);
        });
    }
    if (bus.orig_proj_on_stop_) bus.orig_proj_on_stop_(self, m);
}

void BattleHookBus::HookProjectileAuraEnter(il2cpp::Object* self, il2cpp::Object* projectile,
                                            const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_proj_aura_enter_) bus.orig_proj_aura_enter_(self, projectile, m);
    if (!bus.custom_active_ || !self || !projectile) return;
    bus.DispatchListeners("ProjectileAuraEnter", [&](IBattleHookListener* l) {
        l->OnProjectileAuraEnter(self, projectile);
    });
}

void BattleHookBus::HookProjectileAuraExit(il2cpp::Object* self, il2cpp::Object* projectile,
                                           const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_proj_aura_exit_) bus.orig_proj_aura_exit_(self, projectile, m);
    if (!bus.custom_active_ || !self || !projectile) return;
    bus.DispatchListeners("ProjectileAuraExit", [&](IBattleHookListener* l) {
        l->OnProjectileAuraExit(self, projectile);
    });
}

bool BattleHookBus::HookTileCheckBuildable(il2cpp::Object* self, il2cpp::Object* char_data,
                                           bool spawn_manually, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self && char_data) {
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
                "Tile.CheckBuildable", [&](IBattleHookListener* l) {
                    std::optional<bool> out;
                    l->OnOverrideTileBuildable(self, char_data, spawn_manually, out);
                    return out;
                })) {
            return *overridden;
        }
    }
    return bus.orig_tile_check_buildable_
               ? bus.orig_tile_check_buildable_(self, char_data, spawn_manually, m)
               : false;
}

bool BattleHookBus::HookTileVerifyOverlap(il2cpp::Object* self, bool spawn_manually,
                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self) {
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
                "Tile.VerifyOverlap", [&](IBattleHookListener* l) {
                    std::optional<bool> out;
                    l->OnOverrideTileVerifyOverlap(self, spawn_manually, out);
                    return out;
                })) {
            return *overridden;
        }
    }
    return bus.orig_tile_verify_overlap_
               ? bus.orig_tile_verify_overlap_(self, spawn_manually, m)
               : false;
}

bool BattleHookBus::HookTileLocateCharacter(il2cpp::Object* self, il2cpp::Object* character,
                                            bool spawn_manually, bool freely_from_deck,
                                            const il2cpp::Method* m) {
    auto& bus = Instance();
    bool prev_overlap = false;
    bool prev_only_manual = false;
    bool forced_overlap = false;
    if (bus.custom_active_ && bus.runtime_ && self && character && !bus.listeners_.empty()) {
        forced_overlap = bus.DispatchUntilHandled("Tile.LocateCharacter", [&](IBattleHookListener* l) {
            bool force_flag = false;
            l->OnBeforeTileLocateCharacter(self, character, force_flag);
            return force_flag;
        });
        if (forced_overlap) {
            GuardTrampoline(bus, "Tile.LocateCharacter.EnableOverlap", [&] {
                prev_overlap = bus.runtime_->GetField<bool>(self, "m_enableOverlap");
                prev_only_manual = bus.runtime_->GetField<bool>(self, "m_onlyManuallyOverlap");
                bus.runtime_->SetField(self, "m_enableOverlap", true);
                bus.runtime_->SetField(self, "m_onlyManuallyOverlap", false);
            });
        }
    }
    const bool ret = bus.orig_tile_locate_character_
                         ? bus.orig_tile_locate_character_(self, character, spawn_manually, freely_from_deck, m)
                         : false;
    if (forced_overlap && bus.runtime_) {
        GuardTrampoline(bus, "Tile.LocateCharacter.RestoreOverlap", [&] {
            auto* box = bus.runtime_->Call(
                self, bus.runtime_->FindBoundMethod(native::MethodId::TileGetBuildSlotsCount));
            const auto slot_cnt = UnboxOr<std::int32_t>(*bus.runtime_, box, 0);
            if (slot_cnt <= 1) {
                bus.runtime_->SetField(self, "m_enableOverlap", prev_overlap);
                bus.runtime_->SetField(self, "m_onlyManuallyOverlap", prev_only_manual);
            }
        });
    }
    return ret;
}

bool BattleHookBus::HookBuildConditionCanBuildOrOverlap(void* self, il2cpp::Object* tile,
                                                        il2cpp::Object* source_data, bool spawn_manually,
                                                        const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && tile && source_data) {
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
                "BuildCondition.CanBuildOrOverlap", [&](IBattleHookListener* l) {
                    std::optional<bool> out;
                    l->OnOverrideBuildConditionCanBuildOrOverlap(tile, source_data, spawn_manually, out);
                    return out;
                })) {
            return *overridden;
        }
    }
    return bus.orig_bc_can_build_or_overlap_
               ? bus.orig_bc_can_build_or_overlap_(self, tile, source_data, spawn_manually, m)
               : false;
}

bool BattleHookBus::HookDeckCardCheckBuildable(il2cpp::Object* self, il2cpp::Object* tile,
                                               bool strict, bool ignore_adv, bool ignore_cost,
                                               const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self && tile) {
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
                "Deck.Card.CheckBuildable", [&](IBattleHookListener* l) {
                    std::optional<bool> out;
                    l->OnOverrideCardBuildable(self, tile, strict, ignore_adv, ignore_cost, out);
                    return out;
                })) {
            return *overridden;
        }
    }
    return bus.orig_card_check_buildable_
               ? bus.orig_card_check_buildable_(self, tile, strict, ignore_adv, ignore_cost, m)
               : false;
}

void BattleHookBus::HookTokenCardFetchDataFromPrefab(il2cpp::Object* self, il2cpp::Object* character,
                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_token_card_fetch_prefab_) {
        bus.orig_token_card_fetch_prefab_(self, character, m);
    }
    if (bus.custom_active_ && self) {
        bus.DispatchListeners("TokenCard.OnFetchDataFromPrefab", [&](IBattleHookListener* l) {
            l->OnTokenCardFetchDataFromPrefab(self, character);
        });
    }
}

void BattleHookBus::HookProjectileOnTick(il2cpp::Object* self, FP delta_time, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.proj_tick_override_active_ && bus.custom_active_ && self) {
        if (bus.DispatchUntilHandled("Projectile.OnTick", [&](IBattleHookListener* l) {
                return l->OnProjectileTick(self, delta_time);
            })) {
            return;
        }
    }
    if (bus.orig_proj_on_tick_) {
        bus.orig_proj_on_tick_(self, delta_time, m);
    }
}

native::Vector2 BattleHookBus::HookEnemyMoveByRoute(il2cpp::Object* self, float delta_time,
                                                    bool* is_hanging, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.enemy_move_override_active_ && bus.custom_active_ && self) {
        bool hanging = false;
        native::Vector2 delta{0.0f, 0.0f};
        if (bus.DispatchUntilHandled("Enemy._MoveByRoute", [&](IBattleHookListener* l) {
                return l->OnEnemyMoveByRoute(self, delta_time, hanging, delta);
            })) {
            if (is_hanging) *is_hanging = hanging;
            return delta;
        }
    }
    if (bus.orig_enemy_move_by_route_) {
        return bus.orig_enemy_move_by_route_(self, delta_time, is_hanging, m);
    }
    if (is_hanging) *is_hanging = true;
    return native::Vector2{0.0f, 0.0f};
}

void BattleHookBus::HookToggleSkillSetToggled(il2cpp::Object* self, bool value, bool force,
                                              const il2cpp::Method* m) {
    auto& bus = Instance();
    bool was_toggled = false;
    if (bus.runtime_ && self) {
        GuardTrampoline(bus, "ToggleSkill.ReadBefore", [&] {
            was_toggled = bus.runtime_->GetField<bool>(self, "m_toggled");
        });
    }
    if (bus.orig_toggle_set_toggled_) {
        bus.orig_toggle_set_toggled_(self, value, force, m);
    }
    if ((!bus.trace_active_ && !bus.custom_active_) || !bus.runtime_ || !self) {
        return;
    }
    bool now_toggled = value;
    GuardTrampoline(bus, "ToggleSkill.ReadAfter", [&] {
        now_toggled = bus.runtime_->GetField<bool>(self, "m_toggled");
    });
    if (was_toggled == now_toggled) return;
    bus.DispatchListeners("ToggleSkill._SetToggledInternal", [&](IBattleHookListener* l) {
        if (now_toggled) l->OnSkillStart(self);
        else l->OnSkillEnd(self);
    });
}

bool BattleHookBus::HookDoApplyModifier(il2cpp::Object* self, Modifier* mod, bool force,
                                        const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_do_apply_modifier_) return false;
    if (!bus.ep_system_active_ || !self || !mod || bus.listeners_.empty()) {
        return bus.orig_do_apply_modifier_(self, mod, force, m);
    }
    bool out_applied = false;
    if (bus.DispatchUntilHandled("Entity.DoApplyModifier", [&](IBattleHookListener* l) {
            return l->OnOverrideDoApplyModifier(self, mod, force, out_applied);
        })) {
        return out_applied;
    }
    bool applied = bus.orig_do_apply_modifier_(self, mod, force, m);
    bus.DispatchListeners("Entity.DoApplyModifier.After", [&](IBattleHookListener* l) {
        l->OnAfterDoApplyModifier(self, mod, force, applied);
    });
    return applied;
}

bool BattleHookBus::HookSetEpInternal(il2cpp::Object* self, FP value, bool force,
                                      std::int32_t cur_type, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_set_ep_internal_) return false;
    if (!bus.ep_system_active_ || !self || bus.listeners_.empty()) {
        return bus.orig_set_ep_internal_(self, value, force, cur_type, m);
    }
    bool out_result = false;
    if (bus.DispatchUntilHandled("Entity.SetEpInternal", [&](IBattleHookListener* l) {
            return l->OnOverrideSetEpInternal(self, value, force, cur_type, out_result);
        })) {
        return out_result;
    }
    return bus.orig_set_ep_internal_(self, value, force, cur_type, m);
}

bool BattleHookBus::HookSetAllEpInternal(il2cpp::Object* self, FP value, bool force,
                                         const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_set_all_ep_internal_) return false;
    const bool applied = bus.orig_set_all_ep_internal_(self, value, force, m);
    if (!bus.ep_system_active_ || !self || bus.listeners_.empty()) return applied;
    bus.DispatchListeners("Entity.SetAllEpInternal.After", [&](IBattleHookListener* l) {
        l->OnAfterSetAllEpInternal(self, value, force, applied);
    });
    return applied;
}

std::int32_t BattleHookBus::HookEntityGetEpRecoveryType(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    const std::int32_t base_val =
        bus.orig_get_ep_recovery_type_ ? bus.orig_get_ep_recovery_type_(self, m) : 0;
    if (!bus.ep_system_active_ || !self || bus.listeners_.empty()) return base_val;
    if (auto overridden = bus.DispatchFirstNonNull<std::optional<std::int32_t>>(
            "Entity.get_epRecoveryType", [&](IBattleHookListener* l) {
                std::optional<std::int32_t> out;
                l->OnOverrideEntityEpRecoveryType(self, base_val, out);
                return out;
            })) {
        return *overridden;
    }
    return base_val;
}

void BattleHookBus::HookEpControllerReset(il2cpp::Object* self, il2cpp::Object* owner,
                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_ep_reset_) {
        bus.orig_ep_reset_(self, owner, m);
    }
    if (!bus.ep_system_active_ || !self || bus.listeners_.empty()) return;
    bus.DispatchListeners("EPController.Reset", [&](IBattleHookListener* l) {
        l->OnAfterEpControllerReset(self, owner);
    });
}

void BattleHookBus::HookEpControllerOnFinish(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self && !bus.listeners_.empty()) {
        bus.DispatchListeners("EPController.OnFinish.Before", [&](IBattleHookListener* l) {
            l->OnBeforeEpControllerFinish(self);
        });
    }
    if (bus.orig_ep_on_finish_) {
        bus.orig_ep_on_finish_(self, m);
    }
}

void BattleHookBus::HookBuffOnBeforeEpBreakFinish(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self && !bus.listeners_.empty()) {
        if (bus.DispatchUntilHandled("Buff.OnBeforeEPBreakFinish", [&](IBattleHookListener* l) {
                return l->OnOverrideBuffBeforeEpBreakFinish(self);
            })) {
            return;
        }
    }
    if (bus.orig_buff_on_before_ep_break_finish_) {
        bus.orig_buff_on_before_ep_break_finish_(self, m);
    }
}

void BattleHookBus::HookBuffOnEpBreakFinish(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self && !bus.listeners_.empty()) {
        if (bus.DispatchUntilHandled("Buff.OnEPBreakFinish", [&](IBattleHookListener* l) {
                return l->OnOverrideBuffEpBreakFinish(self);
            })) {
            return;
        }
    }
    if (bus.orig_buff_on_ep_break_finish_) {
        bus.orig_buff_on_ep_break_finish_(self, m);
    }
}

bool BattleHookBus::HookNodeAssignEpBreakRecoveryToBbExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                             std::int32_t source_type,
                                                             ContextSnapshot* snapshot,
                                                             const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_node_assign_ep_break_to_bb_) return false;
    if (!bus.ep_system_active_ || !self || !snapshot || bus.listeners_.empty()) {
        return bus.orig_node_assign_ep_break_to_bb_(self, bb, source_type, snapshot, m);
    }
    bool out_result = false;
    if (bus.DispatchUntilHandled("Nodes.AssignEPBreakRecoveryToBB.Execute", [&](IBattleHookListener* l) {
            return l->OnOverrideAssignEpBreakRecoveryToBbNode(self, bb, source_type, snapshot, out_result);
        })) {
        return out_result;
    }
    return bus.orig_node_assign_ep_break_to_bb_(self, bb, source_type, snapshot, m);
}

void BattleHookBus::HookEpControllerOnTick(il2cpp::Object* self, FP delta_time,
                                           const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_ep_on_tick_) return;
    if (!bus.ep_system_active_ || !self || bus.listeners_.empty()) {
        bus.orig_ep_on_tick_(self, delta_time, m);
        return;
    }
    const bool handled = bus.DispatchUntilHandled("EPController.OnTick", [&](IBattleHookListener* l) {
        return l->OnOverrideEpControllerTick(self, delta_time);
    });
    if (!handled) {
        bus.orig_ep_on_tick_(self, delta_time, m);
    }
    bus.DispatchListeners("EPController.OnTick.After", [&](IBattleHookListener* l) {
        l->OnAfterEpControllerTick(self, delta_time);
    });
}

void BattleHookBus::HookEpControllerReduceCooldown(il2cpp::Object* self, FP delta_seconds,
                                                   const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_ep_reduce_cooldown_) return;
    if (!bus.ep_system_active_ || !self || bus.listeners_.empty()) {
        bus.orig_ep_reduce_cooldown_(self, delta_seconds, m);
        return;
    }
    if (bus.DispatchUntilHandled(
            "EPController.ReduceEpBreakCooldownDuration",
            [&](IBattleHookListener* l) { return l->OnOverrideEpReduceCooldown(self, delta_seconds); },
            /*snapshot=*/true)) {
        return;
    }
    bus.orig_ep_reduce_cooldown_(self, delta_seconds, m);
    bus.DispatchListeners(
        "EPController.ReduceEpBreakCooldownDuration.After",
        [&](IBattleHookListener* l) { l->OnAfterEpReduceCooldown(self, delta_seconds); },
        /*snapshot=*/true);
}

std::int64_t BattleHookBus::HookEpControllerGetAbnormalFlagMask(il2cpp::Object* self,
                                                                const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self) {
        if (auto overridden = bus.DispatchFirstNonNull<std::optional<std::int64_t>>(
                "EPController.get_abnormalFlagMask", [&](IBattleHookListener* l) {
                    std::optional<std::int64_t> out;
                    l->OnOverrideEpAbnormalFlagMask(self, out);
                    return out;
                })) {
            return *overridden;
        }
    }
    return bus.orig_ep_abnormal_flag_mask_ ? bus.orig_ep_abnormal_flag_mask_(self, m) : 0;
}

void BattleHookBus::HookEntityUpdateEpRecovery(il2cpp::Object* self, FP delta_time,
                                               const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_update_ep_recovery_) return;
    bus.orig_update_ep_recovery_(self, delta_time, m);
    if (!bus.ep_system_active_ || !self) return;
    bus.DispatchListeners("Entity._UpdateEpRecovery", [&](IBattleHookListener* l) {
        l->OnAfterUpdateEpRecovery(self, delta_time);
    });
}

void BattleHookBus::HookEntityOnAttributeDirty(il2cpp::Object* self, std::int32_t attr_type,
                                               FP old_value, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_on_attr_dirty_) return;
    bus.orig_on_attr_dirty_(self, attr_type, old_value, m);
    if (!bus.ep_system_active_ || !self) return;
    bus.DispatchListeners("Entity.OnAttributeDirty", [&](IBattleHookListener* l) {
        l->OnAfterAttributeDirty(self, attr_type, old_value);
    });
}

bool BattleHookBus::HookNodeIsTargetInEpBreakExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                     std::int32_t source_type, ContextSnapshot* snapshot,
                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_node_is_in_ep_break_) return false;
    if (!bus.ep_system_active_ || !self || !snapshot || bus.listeners_.empty()) {
        return bus.orig_node_is_in_ep_break_(self, bb, source_type, snapshot, m);
    }
    bool out_result = false;
    if (bus.DispatchUntilHandled("Nodes.IsTargetInEPBreakRecovery.Execute", [&](IBattleHookListener* l) {
            return l->OnOverrideIsTargetInEpBreakNode(self, bb, source_type, snapshot, out_result);
        })) {
        return out_result;
    }
    return bus.orig_node_is_in_ep_break_(self, bb, source_type, snapshot, m);
}

bool BattleHookBus::HookNodeFilterEpBreakTypeExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                     std::int32_t source_type, ContextSnapshot* snapshot,
                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_node_filter_ep_type_) return false;
    if (!bus.ep_system_active_ || !self || !snapshot || bus.listeners_.empty()) {
        return bus.orig_node_filter_ep_type_(self, bb, source_type, snapshot, m);
    }
    bool out_result = false;
    if (bus.DispatchUntilHandled("Nodes.FilterEPBreakRecoveryType.Execute", [&](IBattleHookListener* l) {
            return l->OnOverrideFilterEpBreakTypeNode(self, bb, source_type, snapshot, out_result);
        })) {
        return out_result;
    }
    return bus.orig_node_filter_ep_type_(self, bb, source_type, snapshot, m);
}

FP BattleHookBus::HookEntityGetMinEpRatio(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    const FP base_ratio = bus.orig_get_min_ep_ratio_ ? bus.orig_get_min_ep_ratio_(self, m) : FP::One();
    if (!bus.ep_system_active_ || !self) return base_ratio;
    if (auto overridden = bus.DispatchFirstNonNull<std::optional<FP>>(
            "Entity.get_minEpRatio", [&](IBattleHookListener* l) {
                std::optional<FP> out;
                l->OnOverrideEntityMinEpRatio(self, base_ratio, out);
                return out;
            })) {
        return *overridden;
    }
    return base_ratio;
}

bool BattleHookBus::HookEntityGetEpIsFull(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    const bool base_val = bus.orig_get_ep_is_full_ ? bus.orig_get_ep_is_full_(self, m) : true;
    if (!bus.ep_system_active_ || !self) return base_val;
    if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
            "Entity.get_epIsFull", [&](IBattleHookListener* l) {
                std::optional<bool> out;
                l->OnOverrideEntityEpIsFull(self, base_val, out);
                return out;
            })) {
        return *overridden;
    }
    return base_val;
}

bool BattleHookBus::HookEntityGetIsEpFreeAll(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    const bool base_val = bus.orig_get_is_ep_free_all_ ? bus.orig_get_is_ep_free_all_(self, m) : false;
    if (base_val || !bus.ep_system_active_ || !self) return base_val;
    if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
            "Entity.get_isEPFreeAll", [&](IBattleHookListener* l) {
                std::optional<bool> out;
                l->OnOverrideEntityIsEpFreeAll(self, base_val, out);
                return out;
            })) {
        return *overridden;
    }
    return base_val;
}

bool BattleHookBus::HookEntityGetIsInEpBreakRecovery(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    const bool base_val = bus.orig_get_is_in_ep_break_ ? bus.orig_get_is_in_ep_break_(self, m) : false;
    if (base_val || !bus.ep_system_active_ || !self) return base_val;
    if (auto overridden = bus.DispatchFirstNonNull<std::optional<bool>>(
            "Entity.get_isInEpBreakRecovery", [&](IBattleHookListener* l) {
                std::optional<bool> out;
                l->OnOverrideEntityIsInEpBreak(self, base_val, out);
                return out;
            })) {
        return *overridden;
    }
    return base_val;
}

bool BattleHookBus::HookNodeCheckTargetEpIsFullExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                       std::int32_t source_type, ContextSnapshot* snapshot,
                                                       const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_node_check_ep_full_) return false;
    if (!bus.ep_system_active_ || !self || !snapshot || bus.listeners_.empty()) {
        return bus.orig_node_check_ep_full_(self, bb, source_type, snapshot, m);
    }
    bool out_result = false;
    if (bus.DispatchUntilHandled("Nodes.CheckTargetEpIsFull.Execute", [&](IBattleHookListener* l) {
            return l->OnOverrideCheckTargetEpIsFullNode(self, bb, source_type, snapshot, out_result);
        })) {
        return out_result;
    }
    return bus.orig_node_check_ep_full_(self, bb, source_type, snapshot, m);
}

bool BattleHookBus::HookNodeFilterByTargetEpRatioExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                         std::int32_t source_type, ContextSnapshot* snapshot,
                                                         const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_node_filter_ep_ratio_) return false;
    if (!bus.ep_system_active_ || !self || !snapshot || bus.listeners_.empty()) {
        return bus.orig_node_filter_ep_ratio_(self, bb, source_type, snapshot, m);
    }
    bool out_result = false;
    if (bus.DispatchUntilHandled("Nodes.FilterByTargetEpRatio.Execute", [&](IBattleHookListener* l) {
            return l->OnOverrideFilterByTargetEpRatioNode(self, bb, source_type, snapshot, out_result);
        })) {
        return out_result;
    }
    return bus.orig_node_filter_ep_ratio_(self, bb, source_type, snapshot, m);
}

bool BattleHookBus::HookFilterUtilEpMinAscHpRatioAsc(il2cpp::Object* candidate, il2cpp::Object* source,
                                                     FP* out_weight, FP* out_prior_weight,
                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    bool ret = bus.orig_filter_ep_min_hp_first_
                   ? bus.orig_filter_ep_min_hp_first_(candidate, source, out_weight, out_prior_weight, m)
                   : false;
    if (!bus.ep_system_active_ || !candidate || !out_weight || !out_prior_weight) return ret;
    bus.DispatchListeners("FilterUtil.EpMinAscHpRatioAsc", [&](IBattleHookListener* l) {
        l->OnAfterFilterEpMinAscHpRatioAsc(candidate, source, out_weight, out_prior_weight, ret);
    });
    return ret;
}

bool BattleHookBus::HookFilterUtilHpRatioAscEpMinAsc(il2cpp::Object* candidate, il2cpp::Object* source,
                                                     FP* out_weight, FP* out_prior_weight,
                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    bool ret = bus.orig_filter_hp_first_ep_min_
                   ? bus.orig_filter_hp_first_ep_min_(candidate, source, out_weight, out_prior_weight, m)
                   : false;
    if (!bus.ep_system_active_ || !candidate || !out_weight || !out_prior_weight) return ret;
    bus.DispatchListeners("FilterUtil.HpRatioAscEpMinAsc", [&](IBattleHookListener* l) {
        l->OnAfterFilterHpRatioAscEpMinAsc(candidate, source, out_weight, out_prior_weight, ret);
    });
    return ret;
}

bool BattleHookBus::HookFilterUtilPreferNotInEpBreak(il2cpp::Object* candidate, il2cpp::Object* source,
                                                     FP* out_weight, FP* out_prior_weight,
                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    bool ret = bus.orig_filter_prefer_not_in_ep_break_
                   ? bus.orig_filter_prefer_not_in_ep_break_(candidate, source, out_weight, out_prior_weight, m)
                   : false;
    if (!bus.ep_system_active_ || !candidate || !out_weight || !out_prior_weight) return ret;
    bus.DispatchListeners("FilterUtil.PreferNotInEpBreak", [&](IBattleHookListener* l) {
        l->OnAfterFilterPreferNotInEpBreak(candidate, source, out_weight, out_prior_weight, ret);
    });
    return ret;
}

bool BattleHookBus::HookFilterUtilPreferInEpBreakAndMinEp(il2cpp::Object* candidate, il2cpp::Object* source,
                                                          FP* out_weight, FP* out_prior_weight,
                                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    bool ret = bus.orig_filter_prefer_in_ep_break_
                   ? bus.orig_filter_prefer_in_ep_break_(candidate, source, out_weight, out_prior_weight, m)
                   : false;
    if (!bus.ep_system_active_ || !candidate || !out_weight || !out_prior_weight) return ret;
    bus.DispatchListeners("FilterUtil.PreferInEpBreakAndMinEp", [&](IBattleHookListener* l) {
        l->OnAfterFilterPreferInEpBreakAndMinEp(candidate, source, out_weight, out_prior_weight, ret);
    });
    return ret;
}

bool BattleHookBus::HookFilterIsInEpBreakRecoveryValidate(il2cpp::Object* self, il2cpp::Object* target,
                                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_validator_ep_break_) return false;
    if (!bus.ep_system_active_ || !self || !target || bus.listeners_.empty()) {
        return bus.orig_validator_ep_break_(self, target, m);
    }
    bool out_result = false;
    if (bus.DispatchUntilHandled("FilterIsInEpBreakRecoveryValidator.Validate", [&](IBattleHookListener* l) {
            return l->OnOverrideFilterIsInEpBreakValidator(self, target, out_result);
        })) {
        return out_result;
    }
    return bus.orig_validator_ep_break_(self, target, m);
}

bool BattleHookBus::HookAbilityStandardOnSpellStart(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.orig_ability_on_spell_start_) return false;
    if (!bus.custom_active_ || !self || bus.listeners_.empty()) {
        return bus.orig_ability_on_spell_start_(self, m);
    }

    constexpr std::uint32_t kMaxAbilitySpellStartDepth = 8;
    if (bus.ability_spell_depth_ >= kMaxAbilitySpellStartDepth) {
        return bus.orig_ability_on_spell_start_(self, m);
    }

    const std::uint32_t depth = bus.ability_spell_depth_;
    DepthGuard guard(bus.ability_spell_depth_);

    AbilitySpellStartContext ctx{};
    ctx.ability = self;
    ctx.depth = depth;

    bus.DispatchListeners("OnBeforeAbilitySpellStart", [&](IBattleHookListener* l) {
        l->OnBeforeAbilitySpellStart(ctx);
    });

    if (ctx.cancelled) {
        if (bus.runtime_) {
            GuardTrampoline(bus, "AbilityStandard.OnSpellStart:DoFinish", [&] {
                std::int32_t reason = ctx.finish_reason;
                bool reset_cd = ctx.reset_cd;
                std::array<void*, 2> args{&reason, &reset_cd};
                bus.runtime_->Call(self, bus.runtime_->FindBoundMethod(native::MethodId::AbilityDoFinish), args);
            });
        }
        return false;
    }

    return bus.orig_ability_on_spell_start_(self, m);
}

il2cpp::Object* BattleHookBus::HookCreateSkill(il2cpp::Object* self, il2cpp::Object* skill_data,
                                               const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && skill_data) {
        if (il2cpp::Object* created = bus.DispatchFirstNonNull<il2cpp::Object*>(
                "BattleController.CreateSkill",
                [&](IBattleHookListener* l) { return l->OnCreateSkill(skill_data); },
                /*snapshot=*/true)) {
            return created;
        }
    }
    return bus.orig_create_skill_ ? bus.orig_create_skill_(self, skill_data, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookAbResourceLoad(il2cpp::Object* self, il2cpp::Object* path,
                                                  const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && path && !bus.listeners_.empty()) {
        if (il2cpp::Object* custom = bus.TryResolveCustomAsset(path)) {
            return custom;
        }
    }
    if (bus.ab_load_observer_) {
        return bus.ab_load_observer_(self, path, m, bus.orig_ab_load_);
    }
    return bus.orig_ab_load_ ? bus.orig_ab_load_(self, path, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookAbResourceLoadGeneric(il2cpp::Object* self, il2cpp::Object* path,
                                                         const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && path && !bus.listeners_.empty()) {
        if (il2cpp::Object* custom = bus.TryResolveCustomAsset(path)) {
            il2cpp::Object* result = custom;
            GuardTrampoline(bus, "ABResourceManager.Load<T>", [&] {
                auto* ret_cls = bus.runtime_->ReturnClass(m);
                result = CoerceLoadedAssetToType(*bus.runtime_, custom, ret_cls);
            });
            return result;
        }
    }
    if (bus.ab_load_observer_) {
        return bus.ab_load_observer_(self, path, m, bus.orig_ab_load_generic_);
    }
    return bus.orig_ab_load_generic_ ? bus.orig_ab_load_generic_(self, path, m) : nullptr;
}

bool BattleHookBus::HookAbResourceCheckExists(il2cpp::Object* self, il2cpp::Object* path,
                                              const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && path && !bus.listeners_.empty()) {
        const std::string path_str = ReadManagedStringChecked(bus, path, "ABResourceManager.CheckExists");
        if (!path_str.empty() &&
            bus.DispatchUntilHandled(
                "ABResourceManager.CheckExists",
                [&](IBattleHookListener* l) { return l->OnCheckCustomAssetExists(path_str); },
                /*snapshot=*/true)) {
            return true;
        }
    }
    return bus.orig_ab_check_exists_ ? bus.orig_ab_check_exists_(self, path, m) : false;
}

bool BattleHookBus::HookAbResourceTryLoad(il2cpp::Object* self, il2cpp::Object* path,
                                          il2cpp::Object** out_obj, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && path && out_obj && !bus.listeners_.empty()) {
        if (il2cpp::Object* custom = bus.TryResolveCustomAsset(path)) {
            *out_obj = custom;
            return true;
        }
    }
    return bus.orig_ab_try_load_ ? bus.orig_ab_try_load_(self, path, out_obj, m) : false;
}

bool BattleHookBus::HookAbResourceTryLoadGeneric(il2cpp::Object* self, il2cpp::Object* path,
                                                 il2cpp::Object** out_obj, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && path && out_obj && !bus.listeners_.empty()) {
        if (il2cpp::Object* custom = bus.TryResolveCustomAsset(path)) {
            il2cpp::Object* resolved = custom;
            GuardTrampoline(bus, "ABResourceManager.TryLoad<T>", [&] {
                il2cpp::Class* param_cls = bus.runtime_->ParameterClass(m, 1);
                if (il2cpp::Object* coerced = CoerceLoadedAssetToType(*bus.runtime_, custom, param_cls)) {
                    resolved = coerced;
                }
            });
            *out_obj = resolved;
            return resolved != nullptr;
        }
    }
    return bus.orig_ab_try_load_generic_ ? bus.orig_ab_try_load_generic_(self, path, out_obj, m) : false;
}

il2cpp::Object* BattleHookBus::HookAbResourceLoadAsync(il2cpp::Object* self, il2cpp::Object* path,
                                                       const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && path && !bus.listeners_.empty()) {
        if (il2cpp::Object* custom = bus.TryResolveCustomAsset(path)) {
            il2cpp::Object* ar = nullptr;
            GuardTrampoline(bus, "ABResourceManager.LoadAsync", [&] {
                auto& rt = *bus.runtime_;
                auto* ar_cls = rt.FindClass("Torappu.Resource", "AsyncResource", "Torappu.Common");
                ar = rt.New(ar_cls, false);
                std::array<void*, 1> args{custom};
                rt.Call(ar, rt.FindBoundMethod(native::MethodId::AsyncResourceCtorObject), args);
            });
            if (ar) return ar;
        }
    }
    return bus.orig_ab_load_async_ ? bus.orig_ab_load_async_(self, path, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookAbResourceLoadAsyncGeneric(il2cpp::Object* self, il2cpp::Object* path,
                                                              const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && path && !bus.listeners_.empty()) {
        if (il2cpp::Object* custom = bus.TryResolveCustomAsset(path)) {
            il2cpp::Object* ar = nullptr;
            GuardTrampoline(bus, "ABResourceManager.LoadAsync<T>", [&] {
                auto& rt = *bus.runtime_;
                auto* ar_cls = rt.FindClass("Torappu.Resource", "AsyncResource", "Torappu.Common");
                ar = rt.New(ar_cls, false);
                std::array<void*, 1> args{custom};
                rt.Call(ar, rt.FindBoundMethod(native::MethodId::AsyncResourceCtorObject), args);
            });
            if (ar) return ar;
        }
    }
    return bus.orig_ab_load_async_generic_ ? bus.orig_ab_load_async_generic_(self, path, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookResourceRouterGetEnemyPath(il2cpp::Object* enemy_key,
                                                              const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && enemy_key && !bus.listeners_.empty()) {
        const std::string key_str = ReadManagedStringChecked(bus, enemy_key, "ResourceRouter.GetEnemyPath");
        if (!key_str.empty()) {
            if (auto routed = bus.DispatchFirstNonNull<std::optional<std::string>>(
                    "ResourceRouter.GetEnemyPath",
                    [&](IBattleHookListener* l) { return l->OnResolveEnemyPrefabKey(key_str); },
                    /*snapshot=*/true)) {
                GuardTrampoline(bus, "ResourceRouter.GetEnemyPath.NewString", [&] {
                    enemy_key = bus.runtime_->NewString(*routed);
                });
            }
        }
    }
    return bus.orig_router_get_enemy_path_ ? bus.orig_router_get_enemy_path_(enemy_key, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookArtCollectionGetAvatarByData(il2cpp::Object* self, il2cpp::Object* data,
                                                                const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self && data) {
        if (il2cpp::Object* sp = bus.DispatchFirstNonNull<il2cpp::Object*>(
                "ArtCollection.GetAvatar(data)",
                [&](IBattleHookListener* l) { return l->OnOverrideArtCollectionAvatar(self, data, {}); },
                /*snapshot=*/true)) {
            return sp;
        }
    }
    return bus.orig_art_get_avatar_data_ ? bus.orig_art_get_avatar_data_(self, data, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookArtCollectionGetAvatarById(il2cpp::Object* self, il2cpp::Object* avatar_id,
                                                              const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && self && avatar_id && !bus.listeners_.empty()) {
        const std::string id_str = ReadManagedStringChecked(bus, avatar_id, "ArtCollection.GetAvatar(string)");
        if (!id_str.empty()) {
            if (il2cpp::Object* sp = bus.DispatchFirstNonNull<il2cpp::Object*>(
                    "ArtCollection.GetAvatar(string)",
                    [&](IBattleHookListener* l) { return l->OnOverrideArtCollectionAvatar(self, nullptr, id_str); },
                    /*snapshot=*/true)) {
                return sp;
            }
        }
    }
    return bus.orig_art_get_avatar_id_ ? bus.orig_art_get_avatar_id_(self, avatar_id, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookArtCollectionGetSkillIcon(il2cpp::Object* self, il2cpp::Object* skill_data,
                                                             const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self && skill_data) {
        if (il2cpp::Object* sp = bus.DispatchFirstNonNull<il2cpp::Object*>(
                "ArtCollection.GetSkillIcon",
                [&](IBattleHookListener* l) { return l->OnOverrideArtCollectionSkillIcon(self, skill_data); },
                /*snapshot=*/true)) {
            return sp;
        }
    }
    return bus.orig_art_get_skill_icon_ ? bus.orig_art_get_skill_icon_(self, skill_data, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookArtCollectionGetIllust(il2cpp::Object* self, il2cpp::Object* data,
                                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && self && data) {
        if (il2cpp::Object* img = bus.DispatchFirstNonNull<il2cpp::Object*>(
                "ArtCollection.GetIllust",
                [&](IBattleHookListener* l) { return l->OnOverrideArtCollectionIllust(self, data); },
                /*snapshot=*/true)) {
            return img;
        }
    }
    return bus.orig_art_get_illust_ ? bus.orig_art_get_illust_(self, data, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookArtCollectionGetEnemyIcon(il2cpp::Object* self, il2cpp::Object* enemy_id,
                                                             const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && self && enemy_id && !bus.listeners_.empty()) {
        const std::string id_str = ReadManagedStringChecked(bus, enemy_id, "ArtCollection.GetEnemyIcon");
        if (!id_str.empty()) {
            if (il2cpp::Object* sp = bus.DispatchFirstNonNull<il2cpp::Object*>(
                    "ArtCollection.GetEnemyIcon",
                    [&](IBattleHookListener* l) { return l->OnOverrideArtCollectionEnemyIcon(self, id_str, false); },
                    /*snapshot=*/true)) {
                return sp;
            }
        }
    }
    return bus.orig_art_get_enemy_icon_ ? bus.orig_art_get_enemy_icon_(self, enemy_id, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookArtCollectionGetEnemyBossHpIcon(il2cpp::Object* self, il2cpp::Object* enemy_id,
                                                                   const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.custom_active_ && bus.runtime_ && self && enemy_id && !bus.listeners_.empty()) {
        const std::string id_str = ReadManagedStringChecked(bus, enemy_id, "ArtCollection.GetEnemyBossHpIcon");
        if (!id_str.empty()) {
            if (il2cpp::Object* sp = bus.DispatchFirstNonNull<il2cpp::Object*>(
                    "ArtCollection.GetEnemyBossHpIcon",
                    [&](IBattleHookListener* l) { return l->OnOverrideArtCollectionEnemyIcon(self, id_str, true); },
                    /*snapshot=*/true)) {
                return sp;
            }
        }
    }
    return bus.orig_art_get_enemy_boss_hp_icon_ ? bus.orig_art_get_enemy_boss_hp_icon_(self, enemy_id, m) : nullptr;
}

void BattleHookBus::HookMapInit(il2cpp::Object* self, il2cpp::Object* map_data, il2cpp::Object* level_data,
                                il2cpp::Object* disallow_list, il2cpp::Object* theme_id,
                                const il2cpp::Method* m) {
    auto& bus = Instance();
    if (self) {
        bus.DispatchListeners(
            "Map.Init.Before",
            [&](IBattleHookListener* l) {
                l->OnBeforeMapInit(self, map_data, level_data, disallow_list, theme_id);
            },
            /*snapshot=*/true);
    }
    if (bus.orig_map_init_) {
        bus.orig_map_init_(self, map_data, level_data, disallow_list, theme_id, m);
    }
    if (self) {
        bus.DispatchListeners(
            "Map.Init.After",
            [&](IBattleHookListener* l) {
                l->OnAfterMapInit(self, map_data, level_data, disallow_list, theme_id);
            },
            /*snapshot=*/true);
    }
}

void BattleHookBus::HookHudUnitEpSliderUpdatePlugin(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self) {
        if (bus.DispatchUntilHandled(
                "UIHudUnitEpSlider.UpdatePlugin",
                [&](IBattleHookListener* l) { return l->OnOverrideHudEpSliderUpdatePlugin(self); },
                /*snapshot=*/true)) {
            return;
        }
    }
    if (bus.orig_hud_ep_update_plugin_) {
        bus.orig_hud_ep_update_plugin_(self, m);
    }
}

void BattleHookBus::HookHudUnitEpSliderOnAppliedModifier(il2cpp::Object* self, il2cpp::Object* arg,
                                                         const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self) {
        if (bus.DispatchUntilHandled(
                "UIHudUnitEpSlider._OnAppliedModifier",
                [&](IBattleHookListener* l) { return l->OnOverrideHudEpSliderAppliedModifier(self, arg); },
                /*snapshot=*/true)) {
            return;
        }
    }
    if (bus.orig_hud_ep_on_applied_modifier_) {
        bus.orig_hud_ep_on_applied_modifier_(self, arg, m);
    }
}

void BattleHookBus::HookHudUnitEpSliderOnElementBreak(il2cpp::Object* self, il2cpp::Object* arg,
                                                      const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self) {
        if (bus.DispatchUntilHandled(
                "UIHudUnitEpSlider._OnElementBreak",
                [&](IBattleHookListener* l) { return l->OnOverrideHudEpSliderElementBreak(self, arg); },
                /*snapshot=*/true)) {
            return;
        }
    }
    if (bus.orig_hud_ep_on_element_break_) {
        bus.orig_hud_ep_on_element_break_(self, arg, m);
    }
}

void BattleHookBus::HookGiantBossUpdateEp(il2cpp::Object* self, il2cpp::Object* owner_iface,
                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self) {
        if (bus.DispatchUntilHandled(
                "UIEnemyGiantBossInfoPanel._UpdateEp",
                [&](IBattleHookListener* l) { return l->OnOverrideGiantBossUpdateEp(self, owner_iface); },
                /*snapshot=*/true)) {
            return;
        }
    }
    if (bus.orig_giant_boss_update_ep_) {
        bus.orig_giant_boss_update_ep_(self, owner_iface, m);
    }
}

void BattleHookBus::HookGiantBossOnElementBreak(il2cpp::Object* self, il2cpp::Object* arg,
                                                const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.ep_system_active_ && self) {
        if (bus.DispatchUntilHandled(
                "UIEnemyGiantBossInfoPanel._OnElementBreak",
                [&](IBattleHookListener* l) { return l->OnOverrideGiantBossElementBreak(self, arg); },
                /*snapshot=*/true)) {
            return;
        }
    }
    if (bus.orig_giant_boss_on_element_break_) {
        bus.orig_giant_boss_on_element_break_(self, arg, m);
    }
}

void BattleHookBus::HookBattleLoggerLogEpModifier(il2cpp::Object* self, Modifier* mod,
                                                  const il2cpp::Method* m) {
    auto& bus = Instance();
    if (mod && (mod->element_type < 0 || mod->element_type >= 6)) {
        return;
    }
    if (bus.orig_logger_log_ep_mod_) {
        bus.orig_logger_log_ep_mod_(self, mod, m);
    }
}

void BattleHookBus::HookBattleLoggerLogEpBreakModifier(il2cpp::Object* self, il2cpp::Object* character,
                                                       std::int32_t element_type,
                                                       const il2cpp::Method* m) {
    auto& bus = Instance();
    if (element_type < 0 || element_type >= 6) {
        return;
    }
    if (bus.orig_logger_log_ep_break_) {
        bus.orig_logger_log_ep_break_(self, character, element_type, m);
    }
}

bool BattleHookBus::HookAutoChessTryGetCurrentVersionId(il2cpp::Object* self, il2cpp::Object* act_id,
                                                        il2cpp::Object** out_version_id,
                                                        const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.autochess_override_active_ && bus.runtime_ && out_version_id != nullptr &&
        !bus.autochess_version_id_.empty()) {
        bool ok = false;
        GuardTrampoline(bus, "AutoChessActivityVersionProvider.TryGetCurrentVersionId", [&] {
            *out_version_id = bus.runtime_->NewString(bus.autochess_version_id_);
            ok = (*out_version_id != nullptr);
        });
        if (ok) return true;
    }
    return bus.orig_autochess_try_get_version_id_
               ? bus.orig_autochess_try_get_version_id_(self, act_id, out_version_id, m)
               : false;
}

void BattleHookBus::HookAutoChessRequestFriendSimpleDatas(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.autochess_override_active_) {
        return;
    }
    if (bus.orig_autochess_request_friends_) {
        bus.orig_autochess_request_friends_(self, m);
    }
}

bool BattleHookBus::HookUiButtonLinkCheckClickFunc(il2cpp::Object* self, il2cpp::Object* ui_button,
                                                   const il2cpp::Method* m) {
    auto& bus = Instance();
    if (!bus.runtime_) {
        return bus.orig_ui_button_link_check_click_
                   ? bus.orig_ui_button_link_check_click_(self, ui_button, m)
                   : true;
    }
    // In offline direct-boot ArkStudioPlayer.exe, Torappu.Network.Networker (ISingletonNotAutoCreate)
    // is never instantiated, so UIButtonLink._CheckCommonAvail inlined inside CheckClickFunc throws
    // NullReferenceException on Networker.instance.isBusy, blocking every UIButton click (Ready / Refresh / Freeze / etc.).
    bool has_networker = false;
    GuardTrampoline(bus, "UIButtonLink.CheckClickFunc.NetworkerCheck", [&] {
        auto& rt = *bus.runtime_;
        if (auto* net_cls = rt.TryFindClass("Torappu.Network", "Networker", "Torappu.Common")) {
            if (rt.HasField(net_cls, "s_instance")) {
                has_networker = (rt.GetStaticField<il2cpp::Object*>(net_cls, "s_instance") != nullptr);
            }
        }
    });
    if (has_networker && bus.orig_ui_button_link_check_click_) {
        return bus.orig_ui_button_link_check_click_(self, ui_button, m);
    }
    if (!ui_button) return false;
    bool allow = true;
    GuardTrampoline(bus, "UIButtonLink.CheckClickFunc.OfflineGuard", [&] {
        auto& rt = *bus.runtime_;
        if (auto* box = rt.Call(ui_button, rt.FindBoundMethod(native::MethodId::UiButtonCheckSelfDefineFuncClick))) {
            if (!*static_cast<const bool*>(rt.Unbox(box))) {
                allow = false;
                return;
            }
        }
        if (auto* box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::GameFlowGetIsTransiting))) {
            if (*static_cast<const bool*>(rt.Unbox(box))) {
                allow = false;
                return;
            }
        }
        if (auto* box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::UiPageControllerGetIsTransiting))) {
            if (*static_cast<const bool*>(rt.Unbox(box))) {
                allow = false;
                return;
            }
        }
    });
    return allow;
}

bool BattleHookBus::HookCooperateCheckEnemyCanExit(il2cpp::Object* self, il2cpp::Object* enemy,
                                                   const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_) {
        return true;
    }
    return bus.orig_coop_check_enemy_can_exit_
               ? bus.orig_coop_check_enemy_can_exit_(self, enemy, m)
               : false;
}

void BattleHookBus::HookMultiplayerBattlePhaseEnter(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && self) {
        if (bus.runtime_) {
            GuardTrampoline(bus, "Multiplayer.BattlePhase.Enter", [&] {
                auto& rt = *bus.runtime_;
                auto* phase_cls = rt.GetObjectClass(self);
                auto* queue_cls = rt.FieldClass(phase_cls, "m_cachedSteps");
                il2cpp::Object* queue = rt.New(queue_cls, true);
                rt.SetField(self, "m_cachedSteps", queue);
                rt.SetField<std::int32_t>(self, "m_preserveCnt", 2);
                rt.SetField<std::uint32_t>(self, "m_receivedStep", 0u);
                rt.SetField<std::uint32_t>(self, "m_receivedStepNotified", 0u);
                rt.SetField<float>(self, "m_playSpeed", 1.0f);
                rt.SetField<float>(self, "m_playFramesOnce", 0.0f);
                rt.SetField<std::int32_t>(self, "m_stride", 1);
                rt.SetField<std::int32_t>(self, "m_leftFrameInStep", 0);
                rt.SetField<std::int32_t>(self, "m_leftFrameInStepInFast", 0);
                rt.SetField<float>(self, "m_idleStartTime", 0.0f);
                rt.SetField<std::int32_t>(self, "m_status", 0);
                rt.SetField(self, "m_gameMode", static_cast<il2cpp::Object*>(nullptr));
                rt.SetField(self, "m_coopGameMode", static_cast<il2cpp::Object*>(nullptr));

                auto* setting_cls =
                    rt.FindClass("Torappu.Multiplayer", "MultiplayerActParam+MultiplayerSetting");
                const auto setting_size = rt.ValueSize(setting_cls);
                std::vector<std::byte> setting_bytes(setting_size);
                bool copied_setting = false;
                if (il2cpp::Object* mgr =
                        rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::MultiplayerMgrGetInstance))) {
                    if (il2cpp::Object* act_param_box = rt.GetFieldValue(mgr, "<actParam>k__BackingField")) {
                        if (il2cpp::Object* s_box = rt.GetFieldValue(act_param_box, "setting")) {
                            std::memcpy(setting_bytes.data(), rt.Unbox(s_box), setting_size);
                            copied_setting = true;
                        }
                    }
                }
                if (!copied_setting) {
                    rt.GetStaticField(setting_cls, "Default", setting_bytes.data(), setting_bytes.size());
                }
                rt.SetField(self, "m_setting", setting_bytes.data(), setting_bytes.size());

                rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::MultiplayerBattleLogMgrStartNewBattle));
                bus.cooperate_handshake_done_ = true;
            });
        }
        return;
    }
    if (bus.orig_coop_battle_phase_enter_) {
        bus.orig_coop_battle_phase_enter_(self, m);
    }
}

bool BattleHookBus::HookUiSyncDataCheckCrossDays(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_) {
        return false;
    }
    return bus.orig_ui_sync_cross_days_ ? bus.orig_ui_sync_cross_days_(self, m) : false;
}

bool BattleHookBus::HookActMultiV3CheckEmoticonTheme(il2cpp::Object* act_id, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_) {
        return false;
    }
    return bus.orig_act_multi_v3_emoticon_ ? bus.orig_act_multi_v3_emoticon_(act_id, m) : false;
}

void BattleHookBus::HookCooperateOnBattleFinishSend(il2cpp::Object* self, const void* settle_info,
                                                    const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_) {
        bus.cooperate_finish_bypassed_ = true;
        if (bus.cooperate_log_fn_) {
            GuardTrampoline(bus, "UICooperateBattleMenuSystemPanel._OnBattleFinishSend", [&] {
                bus.cooperate_log_fn_("cooperate_finish_bypassed");
            });
        }
        return;
    }
    if (bus.orig_coop_on_battle_finish_send_) {
        bus.orig_coop_on_battle_finish_send_(self, settle_info, m);
    }
}

il2cpp::Object* BattleHookBus::HookBattleCostGetCostStatus(il2cpp::Object* self, std::int32_t side,
                                                           const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.cooperate_shared_cost_ && side != 0) {
        side = 1;  // PlayerSide.SIDE_A
    }
    return bus.orig_cost_get_status_ ? bus.orig_cost_get_status_(self, side, m) : nullptr;
}

il2cpp::Object* BattleHookBus::HookBattleCostGetCostTimer(il2cpp::Object* self, std::int32_t side,
                                                          const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.cooperate_shared_cost_ && side != 0) {
        side = 1;  // PlayerSide.SIDE_A
    }
    return bus.orig_cost_get_timer_ ? bus.orig_cost_get_timer_(self, side, m) : nullptr;
}

void BattleHookBus::HookBattleCostUpdateCost(il2cpp::Object* self, FP fixed_delta_time, std::int32_t side,
                                             const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.cooperate_shared_cost_ && side != 1) {
        return;
    }
    if (bus.orig_cost_update_) {
        bus.orig_cost_update_(self, fixed_delta_time, side, m);
    }
}

void BattleHookBus::HookBattleCostInitForSide(il2cpp::Object* self, std::int32_t side, std::int32_t max_cost,
                                              std::int32_t min_cost, std::int32_t initial_cost,
                                              std::int32_t init_min_cost_up, std::int32_t init_cost_up,
                                              float cost_increase_time, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_cost_init_for_side_) {
        bus.orig_cost_init_for_side_(self, side, max_cost, min_cost, initial_cost, init_min_cost_up,
                                     init_cost_up, cost_increase_time, m);
    }
    if (!bus.cooperate_override_active_ || !bus.cooperate_shared_cost_ || !bus.runtime_ || !self) {
        return;
    }
    GuardTrampoline(bus, "BattleCostManager.InitCostForSide.SharePool", [&] {
        auto& rt = *bus.runtime_;
        std::int32_t side_a = 1;
        auto alias_dict = [&](std::string_view field_name, std::int32_t target_side) {
            il2cpp::Object* dict = rt.GetField<il2cpp::Object*>(self, field_name);
            if (!dict) return;
            std::array<void*, 1> a_args{&side_a};
            if (!UnboxOr<bool>(rt, rt.Call(dict, "ContainsKey", a_args), false)) return;
            std::array<void*, 1> t_args{&target_side};
            if (!UnboxOr<bool>(rt, rt.Call(dict, "ContainsKey", t_args), false)) return;
            il2cpp::Object* shared_obj = rt.Call(dict, "get_Item", a_args);
            if (!shared_obj) return;
            std::array<void*, 2> set_args{&target_side, shared_obj};
            rt.Call(dict, "set_Item", set_args);
        };
        if (side == 1) {
            for (std::int32_t other = 2; other <= 4; ++other) {
                alias_dict("m_costStatusDict", other);
                alias_dict("m_costTimerDict", other);
                alias_dict("m_costTimerModifiers", other);
            }
        } else if (side > 1) {
            alias_dict("m_costStatusDict", side);
            alias_dict("m_costTimerDict", side);
            alias_dict("m_costTimerModifiers", side);
        }
    });
}

std::int32_t BattleHookBus::HookBattleControllerGetNumCharacterLimit(il2cpp::Object* self, std::int32_t side,
                                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.cooperate_shared_deploy_) {
        side = 1;  // PlayerSide.SIDE_A
    }
    return bus.orig_bc_get_num_char_limit_ ? bus.orig_bc_get_num_char_limit_(self, side, m) : 0;
}

std::int32_t BattleHookBus::HookBattleControllerSetNumCharacterLimit(il2cpp::Object* self, std::int32_t value,
                                                                     std::int32_t side,
                                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.cooperate_shared_deploy_) {
        side = 1;  // PlayerSide.SIDE_A
    }
    return bus.orig_bc_set_num_char_limit_ ? bus.orig_bc_set_num_char_limit_(self, value, side, m) : 0;
}

std::int32_t BattleHookBus::HookBattleControllerGetRemainingCharacterCnt(il2cpp::Object* self,
                                                                         std::int32_t side,
                                                                         const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.cooperate_shared_deploy_ && bus.runtime_ && self &&
        bus.orig_bc_get_num_char_limit_) {
        std::int32_t result = 0;
        bool ok = false;
        GuardTrampoline(bus, "BattleController.GetRemainingAvailableCharacterCnt.Shared", [&] {
            auto& rt = *bus.runtime_;
            const std::int32_t limit = bus.orig_bc_get_num_char_limit_(self, 1, nullptr);
            std::int32_t total_deployed = 0;
            if (il2cpp::Object* um = rt.Call(self, "get_unitManager")) {
                if (il2cpp::Object* cnt_dict = rt.GetField<il2cpp::Object*>(um, "m_activePlayerCharacterCnt")) {
                    const auto* get_cnt =
                        rt.FindBoundMethod(native::MethodId::UnitManagerGetPlayerCharacterCnt);
                    for (std::int32_t s = 1; s <= 4; ++s) {
                        std::int32_t key = s;
                        std::array<void*, 1> kargs{&key};
                        if (UnboxOr<bool>(rt, rt.Call(cnt_dict, "ContainsKey", kargs), false)) {
                            total_deployed += UnboxOr<std::int32_t>(rt, rt.Call(um, get_cnt, kargs), 0);
                        }
                    }
                }
            }
            result = std::max<std::int32_t>(0, limit - total_deployed);
            ok = true;
        });
        if (ok) return result;
    }
    return bus.orig_bc_get_remaining_char_cnt_
               ? bus.orig_bc_get_remaining_char_cnt_(self, side, m)
               : 0;
}

void BattleHookBus::HookCooperateSwitchOutBattleStart(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.runtime_ && self) {
        bool switched = false;
        GuardTrampoline(bus, "CooperateUIPlugin.SwitchOutFromUICooperateBattleStartState", [&] {
            auto& rt = *bus.runtime_;
            il2cpp::Object* uc = rt.Call(self, "get_uiController");
            il2cpp::Object* sm = uc ? rt.Call(uc, "get_stateMachine") : nullptr;
            if (sm) {
                std::int32_t playing = 2;  // UIStateEnum.PLAYING
                std::array<void*, 1> args{&playing};
                rt.Call(sm, rt.FindBoundMethod(native::MethodId::StateMachineSwitchState), args);
                switched = true;
            }
        });
        if (switched) return;
    }
    if (bus.orig_coop_switch_out_battle_start_) {
        bus.orig_coop_switch_out_battle_start_(self, m);
    }
}

void BattleHookBus::HookCooperateOnBeforeFirstWave(il2cpp::Object* self, il2cpp::Object* arg,
                                                   const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_) {
        return;
    }
    if (bus.orig_coop_on_before_first_wave_) {
        bus.orig_coop_on_before_first_wave_(self, arg, m);
    }
}

void BattleHookBus::HookCooperateShowIdentityOnInit(il2cpp::Object* self, std::int32_t state,
                                                    il2cpp::Object* state_machine,
                                                    const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_coop_show_identity_on_init_) {
        bus.orig_coop_show_identity_on_init_(self, state, state_machine, m);
    }
    if (bus.cooperate_override_active_ && bus.runtime_ && self) {
        GuardTrampoline(bus, "UICooperateShowIdentityBuffState.OnInit.Hide", [&] {
            auto& rt = *bus.runtime_;
            auto hide_component = [&](std::string_view field_name) {
                il2cpp::Object* comp = rt.GetField<il2cpp::Object*>(self, field_name);
                if (!comp) return;
                il2cpp::Object* go = rt.Call(comp, "get_gameObject");
                if (!go) return;
                bool active = false;
                std::array<void*, 1> args{&active};
                rt.Call(go, "SetActive", args);
            };
            hide_component("m_panel");
            hide_component("m_wavePanel");
        });
    }
}

void BattleHookBus::HookCooperateShowIdentityOnEnter(il2cpp::Object* self, std::int32_t last_state,
                                                     const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.cooperate_override_active_ && bus.runtime_ && self) {
        bool skipped = false;
        GuardTrampoline(bus, "UICooperateShowIdentityBuffState.OnEnter.Skip", [&] {
            auto& rt = *bus.runtime_;
            auto hide_component = [&](std::string_view field_name) {
                il2cpp::Object* comp = rt.GetField<il2cpp::Object*>(self, field_name);
                if (!comp) return;
                il2cpp::Object* go = rt.Call(comp, "get_gameObject");
                if (!go) return;
                bool active = false;
                std::array<void*, 1> args{&active};
                rt.Call(go, "SetActive", args);
            };
            hide_component("m_panel");
            hide_component("m_wavePanel");
            il2cpp::Object* sm = rt.Call(self, "get_stateMachine");
            if (sm) {
                std::int32_t playing = 2;  // UIStateEnum.PLAYING
                std::array<void*, 1> args{&playing};
                rt.Call(sm, rt.FindBoundMethod(native::MethodId::StateMachineSwitchState), args);
                skipped = true;
            }
        });
        if (skipped) return;
    }
    if (bus.orig_coop_show_identity_on_enter_) {
        bus.orig_coop_show_identity_on_enter_(self, last_state, m);
    }
}

void BattleHookBus::HookCooperateTopBarOnGameReady(il2cpp::Object* self, const il2cpp::Method* m) {
    auto& bus = Instance();
    if (bus.orig_coop_topbar_on_game_ready_) {
        bus.orig_coop_topbar_on_game_ready_(self, m);
    }
    if (bus.cooperate_override_active_ && bus.runtime_ && self) {
        GuardTrampoline(bus, "UICooperateBattleTopBar.OnGameReady.HideTaskPanels", [&] {
            auto& rt = *bus.runtime_;
            auto hide_component = [&](std::string_view field_name) {
                il2cpp::Object* comp = rt.GetField<il2cpp::Object*>(self, field_name);
                if (!comp) return;
                il2cpp::Object* go = rt.Call(comp, "get_gameObject");
                if (!go) return;
                bool active = false;
                std::array<void*, 1> args{&active};
                rt.Call(go, "SetActive", args);
            };
            hide_component("_taskView");
            hide_component("_fortressTaskPanel");
            hide_component("_fortressTaskLastWavePanel");
            hide_component("_cooperateScoreStatusPanel");
            hide_component("_cooperateSailBoatStatusPanel");
            hide_component("_footballTimer");
        });
    }
}

}  // namespace ark::engine
