#include "custom_injector.h"
#include "custom_injector_internal.h"

#include <algorithm>
#include <array>
#include <string>
#include <unordered_set>
#include <utility>
#include <vector>

namespace ark::engine {
namespace {

using il2cpp::Class;
using il2cpp::Object;
using il2cpp::Runtime;
using namespace injector_detail;

template <typename Map>
void DetachMap(Map& m) noexcept {
    for (auto& [_, handle] : m) {
        handle.Detach();
    }
    m.clear();
}

template <typename Vec>
void DetachVec(Vec& v) noexcept {
    for (auto& handle : v) {
        handle.Detach();
    }
    v.clear();
}

std::string_view FindObjectConfigPathField(Runtime& rt, Class* oc_cls) {
    std::vector<std::string_view> string_fields;
    for (const auto& f : rt.InstanceFields(oc_cls)) {
        if (rt.ClassName(f.type) == "System.String") {
            string_fields.push_back(f.name);
            const std::string low = util::NormalizeAssetPath(f.name);
            if (low.find("path") != std::string::npos || low.find("res") != std::string::npos ||
                low.find("asset") != std::string::npos || low.find("key") != std::string::npos) {
                return f.name;
            }
        }
    }
    return string_fields.size() == 1 ? string_fields[0] : std::string_view{};
}

void PreloadSinglePoolPath(Runtime& rt, Object* preload_configs,
                           std::unordered_set<std::string>& known_pool_paths,
                           std::string_view logical_path,
                           std::vector<std::string>& preloaded_log) {
    if (logical_path.empty()) return;
    const std::string norm_path = util::NormalizeAssetPath(logical_path);
    if (!norm_path.empty() && !known_pool_paths.insert(norm_path).second) {
        preloaded_log.push_back(std::string(logical_path));
        return;
    }
    Object* path_str = rt.NewString(logical_path);
    {
        std::array<void*, 1> cargs{path_str};
        if (UnboxOr<bool>(
                rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::PoolManagerContainsPool), cargs),
                false)) {
            preloaded_log.push_back(std::string(logical_path));
            return;
        }
    }

    bool loaded_pool = false;
    if (Class* oc_cls = rt.TryFindClass("Torappu.ObjectPool", "PoolManager+ObjectConfig")) {
        try {
            Object* oc_box = rt.New(oc_cls, false);
            Object* sample_box = nullptr;
            if (preload_configs) {
                if (const auto* count_m = rt.TryFindMethod(preload_configs, "get_Count", 0)) {
                    const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(preload_configs, count_m), 0);
                    if (cnt > 0) {
                        if (const auto* item_m = rt.TryFindMethod(preload_configs, "get_Item", 1)) {
                            std::int32_t zero = 0;
                            std::array<void*, 1> a{&zero};
                            sample_box = rt.Call(preload_configs, item_m, a);
                        }
                    }
                }
            }
            SafeSetEnum(rt, oc_box, "sourceType", 0);  // PoolManager.ObjectConfig.SourceType.RESOURCE = 0
            const std::string_view path_field = FindObjectConfigPathField(rt, oc_cls);
            for (const auto& f : rt.InstanceFields(oc_cls)) {
                if (sample_box && rt.IsValueType(f.type) && f.name != "sourceType") {
                    // Copy default pool options struct (e.g. GameObjectPool.Options) cleanly from a real sample
                    if (Object* sub_val = rt.GetFieldValue(sample_box, f)) {
                        rt.SetField(oc_box, f.name, rt.Unbox(sub_val), rt.ValueSize(f.type));
                    }
                }
            }
            if (!path_field.empty()) {
                SetRef(rt, oc_box, path_field, path_str);
                std::array<void*, 1> pargs{rt.Unbox(oc_box)};
                rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::PoolManagerLoadPool), pargs);
                loaded_pool = true;
            }
        } catch (const std::exception&) {
            loaded_pool = false;
        }
    }

    if (!loaded_pool) {
        std::array<void*, 1> largs{path_str};
        rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::LoadResource), largs);
    }
    preloaded_log.push_back(std::string(logical_path));
}

void NotifyHostTokenCards(Runtime& rt, Object* entity,
                          const std::unordered_map<std::string, CustomTokenDef>& token_configs,
                          bool spawned, bool verify_character) {
    if (verify_character) {
        auto* char_cls = rt.TryFindClass("Torappu.Battle", "Character");
        if (!char_cls || !rt.IsInstance(entity, char_cls)) return;
    }
    Object* cdata = rt.Call(entity, "get_data");
    if (!cdata) return;
    if (spawned) {
        const std::string cid = ReadStrOr(rt, rt.GetField<Object*>(cdata, "id"));
        if (token_configs.contains(cid)) return;
    }
    // Pure vanilla host -> TokenCard host-alive sync for 1:N host tokens.
    // Recharging is strictly user-controlled via official Nodes.RechargeTokenByKey or ark.rechargeCard.
    if (rt.GetField<bool>(cdata, "isToken")) return;
    const auto host_card_uid = rt.GetField<std::uint32_t>(cdata, "uniqueId");
    if (host_card_uid == 0) return;

    Object* bc = TrySingletonInstance(rt, "Torappu.Battle", "BattleController");
    if (!bc) return;
    std::int32_t side0 = 0;
    std::array<void*, 1> dargs{&side0};
    Object* deck = rt.Call(bc, rt.FindBoundMethod(native::MethodId::GetSideDeck), dargs);
    if (!deck) return;

    Object* cards = rt.GetField<Object*>(deck, "m_cards");
    if (!cards) return;
    auto* tc_cls = rt.TryFindClass("Torappu.Battle", "Deck+TokenCard");
    if (!tc_cls) return;
    const std::size_t n = rt.ArrayLength(cards);
    const auto* notify_method = rt.FindBoundMethod(
        spawned ? native::MethodId::TokenCardOnHostSpawned : native::MethodId::TokenCardOnHostRecycled);
    for (std::size_t i = 0; i < n; ++i) {
        Object* card = rt.ArrayGetValue(cards, i);
        if (!card || !rt.IsInstance(card, tc_cls)) continue;
        Object* tdata = rt.GetField<Object*>(card, "m_data");
        if (!tdata) continue;
        if (rt.GetField<std::uint32_t>(tdata, "tokenOrHostUniqueId") != host_card_uid) continue;

        const bool host_alive = rt.GetField<bool>(card, "m_hostIsAlive");
        if (spawned ? !host_alive : host_alive) {
            rt.Call(card, notify_method);
        }
    }
}

}  // namespace

CustomInjector::~CustomInjector() {
    if (bus_) bus_->RemoveListener(this);
    Clear(bound_runtime_);
}

void CustomInjector::Attach(BattleHookBus& bus) {
    bus_ = &bus;
    bus.AddListener(this, kPriorityInjector);
}

void CustomInjector::TrackedDictPut(Runtime& rt, SingletonDbSlot slot, Object* dict,
                                    std::string_view key, Object* val_obj) {
    if (!dict || key.empty()) return;
    Object* key_str = rt.NewString(key);
    auto& slot_map = db_backups_[static_cast<std::size_t>(slot)];
    const std::string key_owned(key);
    if (!slot_map.contains(key_owned)) {
        DbEntryBackup backup{};
        std::array<void*, 1> kargs{key_str};
        if (Unbox<bool>(rt, rt.Call(dict, "ContainsKey", kargs))) {
            backup.had_original = true;
            if (Object* orig = rt.Call(dict, "get_Item", kargs)) {
                backup.original_root.Reset(rt, orig);
            }
        }
        slot_map.emplace(key_owned, std::move(backup));
    }
    DictPut(rt, dict, key_str, val_obj);
}

void CustomInjector::Clear(Runtime* runtime) noexcept {
    if (runtime) {
        const auto resolve_db_map = [runtime](SingletonDbSlot slot) noexcept -> Object* {
            try {
                switch (slot) {
                case SingletonDbSlot::RangeDbDataMap:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu", "RangeDB"))
                        return runtime->GetField<Object*>(db, "m_dataMap");
                    break;
                case SingletonDbSlot::BuffDbDataMap:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu.Battle", "BuffDB"))
                        return runtime->GetField<Object*>(db, "m_dataMap");
                    break;
                case SingletonDbSlot::BuffDbTemplates:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu.Battle", "BuffDB"))
                        return runtime->GetField<Object*>(db, "m_buffTemplates");
                    break;
                case SingletonDbSlot::BuffTemplateDbDataMap:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu.Battle", "BuffTemplateDB"))
                        return runtime->GetField<Object*>(db, "m_dataMap");
                    break;
                case SingletonDbSlot::SkillDbDataMap:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu", "SkillDB"))
                        return runtime->GetField<Object*>(db, "m_dataMap");
                    break;
                case SingletonDbSlot::CharacterDbDataMap:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu", "CharacterDB"))
                        return runtime->GetField<Object*>(db, "m_dataMap");
                    break;
                case SingletonDbSlot::TokenDbDataMap:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu", "TokenDB"))
                        return runtime->GetField<Object*>(db, "m_dataMap");
                    break;
                case SingletonDbSlot::SkinDbCharSkins:
                    if (Object* db = TrySingletonInstance(*runtime, "Torappu", "SkinDB")) {
                        if (Object* tbl = runtime->Call(db, "get_instData")) {
                            return runtime->GetField<Object*>(tbl, "charSkins");
                        }
                    }
                    break;
                }
            } catch (...) {}
            return nullptr;
        };

        for (std::size_t s = 0; s < db_backups_.size(); ++s) {
            auto& slot_map = db_backups_[s];
            if (slot_map.empty()) continue;
            Object* dict = resolve_db_map(static_cast<SingletonDbSlot>(s));
            if (dict) {
                for (auto& [key, backup] : slot_map) {
                    try {
                        Object* key_str = runtime->NewString(key);
                        if (backup.had_original) {
                            Object* orig = backup.original_root ? backup.original_root.Get() : nullptr;
                            DictPut(*runtime, dict, key_str, orig);
                        } else {
                            std::array<void*, 1> kargs{key_str};
                            if (Unbox<bool>(*runtime, runtime->Call(dict, "ContainsKey", kargs))) {
                                runtime->Call(dict, "Remove", kargs);
                            }
                        }
                    } catch (...) {}
                }
            }
            slot_map.clear();
        }

        // Release UI illust/sprite caches and virtual prototype GameObjects before owned textures/assets.
        ui_illust_cache_.clear();
        ui_sprite_cache_.clear();
        virtual_assets_.clear();

        // Unroot cached external asset objects BEFORE unloading external AssetBundles.
        loaded_external_objects_.clear();
        for (auto& [_, bundle_root] : loaded_external_bundles_) {
            if (!bundle_root) continue;
            try {
                if (Object* bundle = bundle_root.Get(); unity::IsAlive(*runtime, bundle)) {
                    bool unload_all = false;
                    std::array<void*, 1> uargs{&unload_all};
                    runtime->Call(bundle, runtime->FindBoundMethod(native::MethodId::AssetBundleUnload), uargs);
                }
            } catch (...) {}
        }
        loaded_external_bundles_.clear();

        // Destroy owned native Unity objects in reverse creation order (materials/assets before textures).
        for (auto it = owned_unity_objects_.rbegin(); it != owned_unity_objects_.rend(); ++it) {
            it->Reset(runtime);
        }
        owned_unity_objects_.clear();

        buff_datas_.clear();
        buff_templates_.clear();
        buff_template_db_datas_.clear();
        enemy_datas_.clear();
        owned_roots_.clear();
    } else {
        for (auto& slot_map : db_backups_) {
            for (auto& [_, backup] : slot_map) {
                backup.original_root.Detach();
            }
            slot_map.clear();
        }
        DetachMap(ui_illust_cache_);
        DetachMap(ui_sprite_cache_);
        DetachMap(virtual_assets_);
        DetachMap(loaded_external_objects_);
        DetachMap(loaded_external_bundles_);
        DetachVec(owned_unity_objects_);
        DetachMap(buff_datas_);
        DetachMap(buff_templates_);
        DetachMap(buff_template_db_datas_);
        DetachMap(enemy_datas_);
        DetachVec(owned_roots_);
    }

    external_assets_.clear();
    custom_skills_.clear();
    skill_mode_switch_.clear();
    op_skin_routes_.clear();
    external_spine_routes_.clear();
    external_enemy_routes_.clear();
    unit_skin_animations_.clear();
    enemy_chassis_routes_.clear();
    token_configs_.clear();
    enemy_configs_.clear();
    ui_avatar_files_.clear();
    ui_portrait_files_.clear();
    ui_skill_icon_files_.clear();
    ui_enemy_icon_files_.clear();
    report_ = {};
    bound_runtime_ = nullptr;
}

// ============================================================================
// Phase 1: Pre-Convert DB Registration, Prototype Synthesis & Predefined Tokens
// ============================================================================

void CustomInjector::PreparePreConvert(Runtime& runtime, const CustomManifest& manifest,
                                       Object* level_data) {
    Clear(&runtime);
    bound_runtime_ = &runtime;
    if (manifest.Empty()) return;

    InjectRanges(runtime, manifest.ranges);
    InjectBuffs(runtime, manifest.buffs);

    for (const auto& [logical_path, def] : manifest.external_assets) {
        const std::string norm = util::NormalizeAssetPath(logical_path);
        if (!norm.empty() && !def.bundle_path.empty()) {
            external_assets_[norm] = def;
        }
    }

    // Register ALL skills & CharacterDB entries + zero-chassis prototypes for custom operators
    for (const auto& op : manifest.operators) {
        try {
            std::string vis_skin;
            std::string vis_char;
            const SkinAnimOverrides op_skin_ov{op.skin_animations, op.skin_mix_settings};
            if (op.external_spine.has_value() && !op.external_spine->Empty()) {
                RegisterExternalSpineSkin(runtime, op.id, *op.external_spine,
                                          !op.skin_id.empty() ? op.skin_id : op.base_operator, 0, 2, 10,
                                          op_skin_ov, vis_skin, vis_char);
            } else {
                ResolveVisualSkin(runtime, op.skin_id, op.base_operator, 2, vis_skin, vis_char, op.id);
                if (vis_skin.empty()) {
                    ResolveVisualSkin(runtime, "char_002_amiya", "", 0, vis_skin, vis_char);
                }
                if (!vis_char.empty()) {
                    op_skin_routes_[op.id] = vis_char;
                }
                if (!op_skin_ov.Empty()) {
                    unit_skin_animations_[op.id] = op_skin_ov;
                }
            }

            if (!op.avatar_file.empty()) {
                ui_avatar_files_[op.id] = op.avatar_file;
            }
            if (!op.portrait_file.empty()) {
                ui_portrait_files_[op.id] = op.portrait_file;
            }
            std::vector<std::string> skill_ids;
            skill_ids.reserve(op.skills.size());
            const auto active_idx = op.ActiveSkillIndex();
            for (std::size_t si = 0; si < op.skills.size(); ++si) {
                std::string eff_sid;
                const bool is_active = (active_idx >= 0 && static_cast<std::size_t>(active_idx) == si);
                const bool needs_mode1 = is_active && SkillNeedsMode1(&op.skills[si], op.base_range_id);
                RegisterSkillInDb(runtime, op.id, op.skills[si], op.auras, is_active, false, "",
                                  needs_mode1, eff_sid);
                skill_ids.push_back(eff_sid);
                if (!op.skills[si].icon_file.empty()) {
                    if (!eff_sid.empty()) ui_skill_icon_files_[eff_sid] = op.skills[si].icon_file;
                    if (!op.skills[si].id.empty()) ui_skill_icon_files_[op.skills[si].id] = op.skills[si].icon_file;
                    if (!op.skills[si].icon_id.empty()) {
                        ui_skill_icon_files_[op.skills[si].icon_id] = op.skills[si].icon_file;
                    }
                }
            }

            RegisterOperatorInCharDb(runtime, op, skill_ids);
            SynthesizeCharacterPrototype(runtime, op);
        } catch (const std::exception& e) {
            report_.errors.push_back("PreConvertOperator(" + op.id + "): " + e.what());
        }
    }

    // Register TokenDB/CharacterDB entries + zero-chassis prototypes for custom tokens/traps
    for (const auto& tok : manifest.tokens) {
        try {
            std::string vis_skin;
            std::string vis_char;
            const SkinAnimOverrides tok_skin_ov{tok.skin_animations, tok.skin_mix_settings};
            if (tok.external_spine.has_value() && !tok.external_spine->Empty()) {
                const std::int32_t st = (tok.root_class == "Trap") ? 1 : 0;
                RegisterExternalSpineSkin(runtime, tok.id, *tok.external_spine,
                                          !tok.skin_id.empty() ? tok.skin_id : tok.base_token, st, 0, 10,
                                          tok_skin_ov, vis_skin, vis_char);
            } else {
                ResolveVisualSkin(runtime, tok.skin_id, tok.base_token, 0, vis_skin, vis_char, tok.id);
                if (!vis_char.empty()) {
                    op_skin_routes_[tok.id] = vis_char;
                }
                if (!tok_skin_ov.Empty()) {
                    unit_skin_animations_[tok.id] = tok_skin_ov;
                }
            }

            if (!tok.avatar_file.empty()) {
                ui_avatar_files_[tok.id] = tok.avatar_file;
            }
            if (!tok.portrait_file.empty()) {
                ui_portrait_files_[tok.id] = tok.portrait_file;
            }
            std::string tok_skill_id;
            if (tok.skill.has_value()) {
                const bool needs_mode1 = SkillNeedsMode1(&*tok.skill, tok.base_range_id);
                RegisterSkillInDb(runtime, tok.id, *tok.skill, tok.auras, true, true, "",
                                  needs_mode1, tok_skill_id);
                if (!tok.skill->icon_file.empty()) {
                    if (!tok_skill_id.empty()) ui_skill_icon_files_[tok_skill_id] = tok.skill->icon_file;
                    if (!tok.skill->id.empty()) ui_skill_icon_files_[tok.skill->id] = tok.skill->icon_file;
                    if (!tok.skill->icon_id.empty()) {
                        ui_skill_icon_files_[tok.skill->icon_id] = tok.skill->icon_file;
                    }
                }
            }

            RegisterTokenInCharDb(runtime, tok, tok_skill_id);
            SynthesizeTokenPrototype(runtime, tok);
        } catch (const std::exception& e) {
            report_.errors.push_back("PreConvertToken(" + tok.id + "): " + e.what());
        }
    }

    // Pre-register enemy chassis routes (or zero-chassis external_spine enemy prototypes!)
    for (const auto& en : manifest.enemies) {
        if (!en.icon_file.empty()) {
            ui_enemy_icon_files_[en.id] = en.icon_file;
        }
        if (en.id.empty()) continue;
        if (en.external_spine.has_value() && !en.external_spine->Empty()) {
            try {
                Object* es = runtime.NewString(en.id);
                std::array<void*, 1> a{es};
                Object* path_obj = runtime.Call(
                    nullptr, runtime.FindBoundMethod(native::MethodId::ResourceRouterGetEnemyPath), a);
                const std::string logical_path = util::NormalizeAssetPath(ReadStrOr(runtime, path_obj));
                if (!logical_path.empty()) {
                    external_enemy_routes_[logical_path] = en;
                }
            } catch (const std::exception& e) {
                report_.errors.push_back("PreConvertEnemy(" + en.id + "): " + e.what());
            }
        } else if (!en.base_enemy.empty()) {
            enemy_chassis_routes_[en.id] = en.base_enemy;
        }
    }

    if (level_data && !manifest.tokens.empty()) {
        InjectPredefinedTokenCards(runtime, manifest, level_data);
    }
}

void CustomInjector::InjectPostConvert(Runtime& runtime, const CustomManifest& manifest,
                                       Object* prepared_input) {
    bound_runtime_ = &runtime;
    if (manifest.Empty()) return;

    EnsureBuffDbSynced(runtime);
    if (prepared_input) {
        PatchOperators(runtime, manifest.operators, prepared_input);
        PatchTokens(runtime, manifest.tokens, manifest.operators, prepared_input);
    }
    BuildCustomEnemies(runtime, manifest.enemies);
    if (prepared_input && (!manifest.preload.enemies.empty() || !manifest.enemies.empty())) {
        if (Object* level_data = runtime.GetField<Object*>(prepared_input, "levelData")) {
            InjectLevelEnemyDbRefs(runtime, manifest, level_data);
        }
    }
}

void CustomInjector::PreSynthesizeExternalAssets(Runtime& rt) {
    bound_runtime_ = &rt;
    for (const auto& [enemy_path, en_def] : external_enemy_routes_) {
        try {
            SynthesizeExternalEnemyPrototype(rt, enemy_path, en_def);
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadExternalEnemy(" + en_def.id + "): " + e.what());
        }
    }
    for (const auto& [skin_path, route] : external_spine_routes_) {
        try {
            SynthesizeExternalSpineSkin(rt, skin_path, route);
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadExternalSpine(" + route.unit_id + "): " + e.what());
        }
    }
}

void CustomInjector::PreloadManifestAssets(Runtime& rt, Object* /*collector*/,
                                           Object* preload_configs, const CustomManifest& manifest) {
    bound_runtime_ = &rt;
    if (manifest.Empty()) return;
    std::unordered_set<std::string> known_pool_paths;

    // 1. Collect & preload all unique effects via ResourceCollector.PreloadSingleEffect
    std::vector<std::string> effects;
    std::unordered_set<std::string> seen_eff;
    const auto add_eff = [&](const std::string& e) {
        if (!e.empty() && seen_eff.insert(e).second) effects.push_back(e);
    };
    for (const auto& e : manifest.preload.effects) add_eff(e);
    for (const auto& b : manifest.buffs) {
        add_eff(b.effect_key);
        add_eff(b.override_effect_key);
    }
    for (const auto& op : manifest.operators) {
        for (const auto& sk : op.skills) {
            for (const auto& e : sk.begin_effects) add_eff(e);
            for (const auto& a : sk.auras) {
                for (const auto& e : a.effects) add_eff(e);
            }
        }
        for (const auto& a : op.auras) {
            for (const auto& e : a.effects) add_eff(e);
        }
        for (const auto& pa : op.projectile_auras) {
            for (const auto& e : pa.effects) add_eff(e);
            add_eff(pa.effect_on_eliminate_pos);
        }
    }
    for (const auto& tok : manifest.tokens) {
        if (tok.skill.has_value()) {
            for (const auto& e : tok.skill->begin_effects) add_eff(e);
            for (const auto& a : tok.skill->auras) {
                for (const auto& e : a.effects) add_eff(e);
            }
            for (const auto& pa : tok.skill->projectile_auras) {
                for (const auto& e : pa.effects) add_eff(e);
                add_eff(pa.effect_on_eliminate_pos);
            }
        }
        for (const auto& a : tok.auras) {
            for (const auto& e : a.effects) add_eff(e);
        }
        for (const auto& pa : tok.projectile_auras) {
            for (const auto& e : pa.effects) add_eff(e);
            add_eff(pa.effect_on_eliminate_pos);
        }
    }
    for (const auto& en : manifest.enemies) {
        for (const auto& pa : en.projectile_auras) {
            for (const auto& e : pa.effects) add_eff(e);
            add_eff(pa.effect_on_eliminate_pos);
        }
    }
    std::unordered_set<std::string> synthetic_effects;
    for (const auto& cef : manifest.custom_effects) {
        if (!cef.effect_key.empty()) synthetic_effects.insert(cef.effect_key);
        add_eff(cef.source_effect_key);
    }
    for (const auto& eff : effects) {
        if (synthetic_effects.contains(eff)) continue;
        try {
            bool is_shared = false;
            std::int32_t count = 10;
            std::array<void*, 3> args{rt.NewString(eff), &is_shared, &count};
            rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ResourceCollectorPreloadSingleEffect), args);
            report_.preloaded_assets.push_back("effect:" + eff);
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadEffect(" + eff + "): " + e.what());
        }
    }

    // 1b. Synthesize isolated color-graded custom effect prototypes & preload their pools
    for (const auto& cef : manifest.custom_effects) {
        try {
            if (SynthesizeCustomEffectPrototype(rt, cef)) {
                bool is_shared = false;
                std::int32_t count = 4;
                std::array<void*, 3> args{rt.NewString(cef.effect_key), &is_shared, &count};
                rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ResourceCollectorPreloadSingleEffect), args);
                report_.preloaded_assets.push_back("custom_effect:" + cef.effect_key);
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("CustomEffect(" + cef.effect_key + "): " + e.what());
        }
    }

    // 2. Collect & preload projectiles via ResourceRouter.GetProjectilePath + PoolManager.LoadPool
    std::vector<std::string> projectiles;
    std::unordered_set<std::string> seen_proj;
    const auto add_proj = [&](const std::string& p) {
        if (!p.empty() && seen_proj.insert(p).second) projectiles.push_back(p);
    };
    for (const auto& p : manifest.preload.projectiles) add_proj(p);
    for (const auto& op : manifest.operators) {
        add_proj(op.base_attack.projectile_key);
        if (op.base_attack.combat_attack) add_proj(op.base_attack.combat_attack->projectile_key);
        for (const auto& sk : op.skills) {
            add_proj(sk.attack_override.projectile_key);
            if (sk.attack_override.combat_attack) add_proj(sk.attack_override.combat_attack->projectile_key);
            if (sk.replacement_attack.has_value()) {
                add_proj(sk.replacement_attack->projectile_key);
            }
        }
    }
    for (const auto& tok : manifest.tokens) {
        add_proj(tok.base_attack.projectile_key);
        if (tok.base_attack.combat_attack) add_proj(tok.base_attack.combat_attack->projectile_key);
        if (tok.skill.has_value()) {
            add_proj(tok.skill->attack_override.projectile_key);
            if (tok.skill->attack_override.combat_attack) {
                add_proj(tok.skill->attack_override.combat_attack->projectile_key);
            }
            if (tok.skill->replacement_attack.has_value()) {
                add_proj(tok.skill->replacement_attack->projectile_key);
            }
        }
    }
    for (const auto& en : manifest.enemies) {
        add_proj(en.base_attack.projectile_key);
    }
    for (const auto& proj : projectiles) {
        try {
            Object* ps = rt.NewString(proj);
            std::array<void*, 1> a{ps};
            Object* path_obj = rt.Call(nullptr,
                                       rt.FindBoundMethod(native::MethodId::ResourceRouterGetProjectilePath), a);
            const std::string path = ReadStrOr(rt, path_obj);
            if (!path.empty()) {
                PreloadSinglePoolPath(rt, preload_configs, known_pool_paths, path, report_.preloaded_assets);
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadProjectile(" + proj + "): " + e.what());
        }
    }

    // 3a. Pre-synthesize zero-chassis external_spine enemy prototypes before enemy pool preloading
    for (const auto& [enemy_path, en_def] : external_enemy_routes_) {
        try {
            SynthesizeExternalEnemyPrototype(rt, enemy_path, en_def);
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadExternalEnemy(" + en_def.id + "): " + e.what());
        }
    }

    // 3. Preload enemies (routed via ResourceRouter.GetEnemyPathHook or external_enemy_routes_)
    std::vector<std::string> enemy_keys;
    std::unordered_set<std::string> seen_en;
    const auto add_en = [&](const std::string& k) {
        if (!k.empty() && seen_en.insert(k).second) enemy_keys.push_back(k);
    };
    for (const auto& k : manifest.preload.enemies) add_en(k);
    for (const auto& en : manifest.enemies) add_en(en.id);
    for (const auto& ek : enemy_keys) {
        try {
            Object* es = rt.NewString(ek);
            std::array<void*, 1> a{es};
            Object* path_obj = rt.Call(nullptr,
                                       rt.FindBoundMethod(native::MethodId::ResourceRouterGetEnemyPath), a);
            const std::string path = ReadStrOr(rt, path_obj);
            if (!path.empty()) {
                PreloadSinglePoolPath(rt, preload_configs, known_pool_paths, path, report_.preloaded_assets);
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadEnemy(" + ek + "): " + e.what());
        }
    }

    // 3b. Pre-synthesize external raw Spine 3.8 skins and register their pools
    for (const auto& [skin_path, route] : external_spine_routes_) {
        try {
            if (SynthesizeExternalSpineSkin(rt, skin_path, route)) {
                PreloadSinglePoolPath(rt, preload_configs, known_pool_paths, skin_path, report_.preloaded_assets);
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadExternalSpine(" + route.unit_id + "): " + e.what());
        }
    }

    // 4. Preload explicit skins & external AssetBundle logical paths
    for (const auto& skin_entry : manifest.preload.skins) {
        if (skin_entry.empty()) continue;
        try {
            std::string logical_skin_path = skin_entry;
            if (logical_skin_path.find('/') == std::string::npos) {
                std::string vis_skin;
                std::string vis_char;
                ResolveVisualSkin(rt, skin_entry, "", 2, vis_skin, vis_char);
                if (vis_skin.empty()) vis_skin = skin_entry;
                if (vis_char.empty()) vis_char = skin_entry;
                std::string battle_prefab_id = vis_skin;
                if (Object* skin_db = TrySingletonInstance(rt, "Torappu", "SkinDB")) {
                    if (const auto* try_get = rt.TryFindMethod(skin_db, "TryGetCharSkin", 2)) {
                        Object* sdata = nullptr;
                        Object* ks = rt.NewString(vis_skin);
                        std::array<void*, 2> sargs{ks, &sdata};
                        if (UnboxOr<bool>(rt, rt.Call(skin_db, try_get, sargs), false) && sdata) {
                            if (rt.HasField(rt.GetObjectClass(sdata), "m_battleSkin")) {
                                if (Object* bs_box = rt.GetFieldValue(sdata, "m_battleSkin")) {
                                    const std::string spid =
                                        ReadStrOr(rt, rt.GetField<Object*>(bs_box, "skinOrPrefabId"));
                                    if (!spid.empty()) battle_prefab_id = spid;
                                }
                            }
                            if (battle_prefab_id == vis_skin) {
                                if (const auto* get_bpid = rt.TryFindMethod(sdata, "GetBattlePrefabId", 0)) {
                                    const std::string bpid = ReadStrOr(rt, rt.Call(sdata, get_bpid));
                                    if (!bpid.empty()) battle_prefab_id = bpid;
                                }
                            }
                        }
                    }
                }
                std::int32_t skin_type = skin_entry.starts_with("trap_") ? 1 : 0;  // SkinType.TRAP : CHARACTER
                std::array<void*, 3> sargs{&skin_type, rt.NewString(battle_prefab_id), rt.NewString(vis_char)};
                Object* routed = rt.Call(
                    nullptr, rt.FindBoundMethod(native::MethodId::ResourceRouterGetSkinPath), sargs);
                const std::string resolved = ReadStrOr(rt, routed);
                if (!resolved.empty()) logical_skin_path = resolved;
            }
            Object* ps = rt.NewString(logical_skin_path);
            std::array<void*, 1> a{ps};
            rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::LoadResource), a);
            report_.preloaded_assets.push_back("skin:" + logical_skin_path);
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadSkin(" + skin_entry + "): " + e.what());
        }
    }
    for (const auto& [logical_path, _] : manifest.external_assets) {
        if (logical_path.empty()) continue;
        try {
            if (Object* obj = OnResolveCustomAsset(logical_path)) {
                (void)obj;
                report_.preloaded_assets.push_back("external:" + logical_path);
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("PreloadExternal(" + logical_path + "): " + e.what());
        }
    }
}

void CustomInjector::InjectPredefinedTokenCards(Runtime& rt, const CustomManifest& manifest,
                                                Object* level_data) {
    if (!level_data || manifest.tokens.empty()) return;

    auto* predef_cls = rt.FindClass("Torappu", "LevelData+PredefinedData");
    auto* ptc_cls = rt.FindClass("Torappu", "LevelData+PredefinedData+PredefinedTokenCard");
    auto* meta_cls = rt.FindClass("Torappu", "CharacterInst+Metadata");
    const std::size_t meta_sz = rt.ValueSize(meta_cls);
    const auto* clone_m = rt.FindBoundMethod(native::MethodId::ObjectMemberwiseClone);

    auto inject_into = [&](std::string_view field_name, bool create_if_null) {
        Object* predef = rt.GetField<Object*>(level_data, field_name);
        if (!predef) {
            if (!create_if_null) return;
            predef = rt.New(predef_cls, true);
            SetRef(rt, level_data, field_name, predef);
        } else {
            // Shallow-clone PredefinedData so cached LevelData objects are never mutated across battles
            predef = rt.Call(predef, clone_m);
            SetRef(rt, level_data, field_name, predef);
        }

        Object* existing = rt.GetField<Object*>(predef, "tokenCards");
        const std::size_t old_len = existing ? rt.ArrayLength(existing) : 0;
        std::unordered_set<std::string> existing_aliases;
        for (std::size_t i = 0; i < old_len; ++i) {
            if (Object* item = rt.ArrayGetValue(existing, i)) {
                const std::string al = ReadStrOr(rt, rt.GetField<Object*>(item, "alias"));
                if (!al.empty()) existing_aliases.insert(al);
            }
        }

        const auto converter_tokens = CollectConverterManagedTokenKeys(manifest.operators);
        std::vector<const CustomTokenDef*> to_add;
        for (const auto& tok : manifest.tokens) {
            if (converter_tokens.contains(tok.id)) continue;
            if (existing_aliases.contains(tok.id)) continue;
            to_add.push_back(&tok);
            existing_aliases.insert(tok.id);
        }
        if (to_add.empty()) return;

        Object* merged = rt.NewArray(ptc_cls, old_len + to_add.size());
        for (std::size_t i = 0; i < old_len; ++i) {
            rt.ArraySetValue(merged, i, rt.ArrayGetValue(existing, i));
        }
        for (std::size_t i = 0; i < to_add.size(); ++i) {
            const auto& tok = *to_add[i];
            Object* card = rt.New(ptc_cls, true);
            SetStr(rt, card, "alias", tok.id);
            rt.SetField<bool>(card, "hidden", tok.hidden);
            rt.SetField<std::int32_t>(card, "initialCnt", tok.initial_cnt);
            rt.SetField<std::int32_t>(card, "skillIndex", tok.skill.has_value() ? 0 : -1);
            const std::int32_t tok_sk_lvl =
                (tok.skill.has_value() && tok.skill->skill_level > 0) ? tok.skill->skill_level : 7;
            rt.SetField<std::int32_t>(card, "mainSkillLvl", tok_sk_lvl);

            Object* meta_box = rt.New(meta_cls, false);
            SetStr(rt, meta_box, "characterKey", tok.id);
            rt.SetField<std::int32_t>(meta_box, "level", 1);
            SetEnumField(rt, meta_box, "phase", 0);
            rt.SetField<std::int32_t>(meta_box, "favorBattlePhase", 0);
            rt.SetField<std::int32_t>(meta_box, "potentialRank", 0);
            rt.SetField(card, "inst", rt.Unbox(meta_box), meta_sz);

            rt.ArraySetValue(merged, old_len + i, card);
        }
        SetRef(rt, predef, "tokenCards", merged);
    };

    inject_into("predefines", true);
    inject_into("hardPredefines", false);
}

void CustomInjector::InjectLevelEnemyDbRefs(Runtime& rt, const CustomManifest& manifest,
                                            Object* level_data) {
    if (!level_data) return;

    std::vector<std::string> desired;
    std::unordered_set<std::string> seen_desired;
    const auto add_desired = [&](const std::string& eid) {
        if (!eid.empty() && seen_desired.insert(eid).second) {
            desired.push_back(eid);
        }
    };
    for (const auto& eid : manifest.preload.enemies) add_desired(eid);
    for (const auto& en : manifest.enemies) add_desired(en.id);
    if (desired.empty()) return;

    auto* ref_cls = rt.TryFindClass("Torappu", "LevelData+EnemyDataDbReference");
    if (!ref_cls) return;

    Object* existing = rt.GetField<Object*>(level_data, "enemyDbRefs");
    const std::size_t old_len = existing ? rt.ArrayLength(existing) : 0;
    std::unordered_set<std::string> existing_ids;
    for (std::size_t i = 0; i < old_len; ++i) {
        if (Object* item = rt.ArrayGetValue(existing, i)) {
            const std::string id = ReadStrOr(rt, rt.GetField<Object*>(item, "id"));
            if (!id.empty()) existing_ids.insert(id);
        }
    }

    std::vector<std::string> to_add;
    for (const auto& eid : desired) {
        if (!existing_ids.contains(eid)) {
            to_add.push_back(eid);
        }
    }
    if (to_add.empty()) return;

    Object* merged = rt.NewArray(ref_cls, old_len + to_add.size());
    for (std::size_t i = 0; i < old_len; ++i) {
        rt.ArraySetValue(merged, i, rt.ArrayGetValue(existing, i));
    }
    for (std::size_t i = 0; i < to_add.size(); ++i) {
        Object* entry = rt.New(ref_cls, true);
        rt.SetField<bool>(entry, "useDb", true);
        SetStr(rt, entry, "id", to_add[i]);
        rt.SetField<std::int32_t>(entry, "level", 0);
        SetRef(rt, entry, "overwrittenData", nullptr);
        rt.ArraySetValue(merged, old_len + i, entry);
    }
    SetRef(rt, level_data, "enemyDbRefs", merged);
}

// ============================================================================
// Virtual Prototype, External AssetBundle & Runtime Lifecycle Hooks
// ============================================================================

bool CustomInjector::OnCheckCustomAssetExists(std::string_view logical_path) {
    if (virtual_assets_.empty() && external_spine_routes_.empty() && external_enemy_routes_.empty() &&
        external_assets_.empty()) {
        return false;
    }
    const std::string key = util::NormalizeAssetPath(logical_path);
    return virtual_assets_.contains(key) || external_spine_routes_.contains(key) ||
           external_enemy_routes_.contains(key) || external_assets_.contains(key);
}

Object* CustomInjector::OnResolveCustomAsset(std::string_view logical_path) {
    if (!bound_runtime_ || (virtual_assets_.empty() && external_spine_routes_.empty() &&
                            external_enemy_routes_.empty() && external_assets_.empty())) {
        return nullptr;
    }
    auto& rt = *bound_runtime_;
    const std::string key = util::NormalizeAssetPath(logical_path);

    if (const auto vit = virtual_assets_.find(key); vit != virtual_assets_.end() && vit->second) {
        return vit->second.Get();
    }
    if (const auto esit = external_spine_routes_.find(key); esit != external_spine_routes_.end()) {
        return SynthesizeExternalSpineSkin(rt, key, esit->second);
    }
    if (const auto eeit = external_enemy_routes_.find(key); eeit != external_enemy_routes_.end()) {
        return SynthesizeExternalEnemyPrototype(rt, key, eeit->second);
    }
    if (const auto lit = loaded_external_objects_.find(key);
        lit != loaded_external_objects_.end() && lit->second) {
        Object* cached = lit->second.Get();
        if (unity::IsAlive(rt, cached)) {
            return cached;
        }
        loaded_external_objects_.erase(lit);
    }

    const auto eit = external_assets_.find(key);
    if (eit == external_assets_.end()) return nullptr;
    const auto& def = eit->second;
    if (def.bundle_path.empty()) return nullptr;

    Object* bundle = nullptr;
    if (const auto bit = loaded_external_bundles_.find(def.bundle_path);
        bit != loaded_external_bundles_.end() && bit->second) {
        Object* cached_bundle = bit->second.Get();
        if (unity::IsAlive(rt, cached_bundle)) {
            bundle = cached_bundle;
        } else {
            loaded_external_bundles_.erase(bit);
        }
    }
    if (!bundle) {
        Object* bp = rt.NewString(def.bundle_path);
        std::array<void*, 1> a{bp};
        bundle = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::AssetBundleLoadFromFile), a);
        if (!unity::IsAlive(rt, bundle)) {
            report_.errors.push_back("ExternalAssetBundle failed to load: " + def.bundle_path);
            return nullptr;
        }
        loaded_external_bundles_[def.bundle_path].Reset(rt, bundle);
    }

    Object* asset = nullptr;
    if (!def.asset_name.empty()) {
        Object* an = rt.NewString(def.asset_name);
        std::array<void*, 1> a{an};
        asset = rt.Call(bundle, rt.FindBoundMethod(native::MethodId::AssetBundleLoadAsset), a);
    } else {
        Object* all = rt.Call(bundle, rt.FindBoundMethod(native::MethodId::AssetBundleLoadAllAssets));
        const std::size_t n = all ? rt.ArrayLength(all) : 0;
        if (n > 0) {
            auto* go_cls = rt.TryFindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
            for (std::size_t i = 0; i < n; ++i) {
                Object* item = rt.ArrayGetValue(all, i);
                if (unity::IsAlive(rt, item)) {
                    if (!asset) asset = item;
                    if (go_cls && rt.IsInstance(item, go_cls)) {
                        asset = item;
                        break;
                    }
                }
            }
        }
    }
    if (unity::IsAlive(rt, asset)) {
        loaded_external_objects_[key].Reset(rt, asset);
        return asset;
    }
    return nullptr;
}

std::optional<std::string> CustomInjector::OnResolveEnemyPrefabKey(std::string_view enemy_key) {
    const auto it = enemy_chassis_routes_.find(std::string(enemy_key));
    if (it != enemy_chassis_routes_.end()) return it->second;
    return std::nullopt;
}

std::optional<std::string> CustomInjector::OnResolveSkinKey(std::string_view key) {
    const std::string k(key);
    if (const auto it = op_skin_routes_.find(k); it != op_skin_routes_.end()) return it->second;
    if (const auto it = enemy_chassis_routes_.find(k); it != enemy_chassis_routes_.end()) return it->second;
    return std::nullopt;
}

void CustomInjector::OnPostCreateSkin(std::string_view unit_id, Object* animator) {
    if (!bound_runtime_ || !animator || unit_skin_animations_.empty()) return;
    const auto it = unit_skin_animations_.find(std::string(unit_id));
    if (it == unit_skin_animations_.end() || it->second.Empty()) return;
    ApplySkinAnimationsToSpineAnimator(*bound_runtime_, animator, it->second.animations,
                                       it->second.mix_settings);
}

bool CustomInjector::OnTryGetBuffTemplate(std::string_view template_key, Object** out_template) {
    if (!bound_runtime_ || !out_template) return false;
    const auto it = buff_templates_.find(std::string(template_key));
    if (it == buff_templates_.end() || !it->second) return false;
    *out_template = it->second.Get();
    return *out_template != nullptr;
}

bool CustomInjector::OnTryGetEnemyData(std::string_view enemy_id, std::int32_t /*level*/,
                                       Object** out_enemy_data) {
    if (!bound_runtime_ || !out_enemy_data) return false;
    const auto it = enemy_datas_.find(std::string(enemy_id));
    if (it == enemy_datas_.end() || !it->second) return false;
    *out_enemy_data = it->second.Get();
    return *out_enemy_data != nullptr;
}

void CustomInjector::OnTokenCardFetchDataFromPrefab(Object* token_card, Object* /*character*/) {
    if (!bound_runtime_ || !token_card || token_configs_.empty()) return;
    auto& rt = *bound_runtime_;
    try {
        Object* cdata = rt.GetField<Object*>(token_card, "m_data");
        if (!cdata) return;
        Object* id_obj = rt.GetField<Object*>(cdata, "id");
        if (!id_obj) return;
        const auto it = token_configs_.find(rt.ReadString(id_obj));
        if (it == token_configs_.end()) return;
        const auto& cfg = it->second;

        if (cfg.occupy_deploy_cnt.has_value()) {
            const bool occ = *cfg.occupy_deploy_cnt;
            rt.SetField(token_card, "m_originOccupiedRemainingCharacterCnt", occ);
            rt.SetField(token_card, "m_dontOccupyDeployCnt", !occ);
        }

        try {
            Object* bc_box = rt.GetFieldValue(token_card, "m_originBuildableCondition");
            if (bc_box) {
                auto* bc_cls = rt.GetObjectClass(bc_box);
                const std::size_t bc_sz = rt.ValueSize(bc_cls);
                SetEnumField(rt, bc_box, "buildableType", cfg.position);
                if (cfg.exclude_occupied_by_walk_enemy.has_value()) {
                    rt.SetField(bc_box, "_excludeOccupiedByWalkEnemy", *cfg.exclude_occupied_by_walk_enemy);
                }
                if (cfg.need_specify_direction.has_value()) {
                    rt.SetField(bc_box, "needSpecifyDirection", *cfg.need_specify_direction);
                }
                if (cfg.limit_by_host_attack_range.has_value()) {
                    rt.SetField(bc_box, "limitByHostAttackRange", *cfg.limit_by_host_attack_range);
                }
                void* raw_bc = rt.Unbox(bc_box);
                rt.SetField(token_card, "m_originBuildableCondition", raw_bc, bc_sz);
                rt.SetField(token_card, "m_buildCondition", raw_bc, bc_sz);
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("TokenCard.BuildCondition(" + cfg.id + "): " + e.what());
        }

        if (cfg.card_policy >= 0) {
            SetEnumField(rt, token_card, "m_cardPolicy", cfg.card_policy);
        }
        SafeSetField(rt, token_card, "m_rechargeOnlyOnce", cfg.recharge_only_once);
        SafeSetField(rt, token_card, "m_isInfinity", cfg.is_infinity);

        const std::int32_t eff_max_deploy = cfg.max_deploy_cnt > 0 ? cfg.max_deploy_cnt : 1;
        const std::int32_t eff_max_stack =
            cfg.max_deck_stack_cnt > 0 ? cfg.max_deck_stack_cnt : std::max<std::int32_t>(1, cfg.initial_cnt);
        SetObscuredInt(rt, token_card, "<maxDeployCnt>k__BackingField", eff_max_deploy);
        SetObscuredInt(rt, token_card, "<maxDeckStackCnt>k__BackingField", eff_max_stack);

        if (cfg.initial_cnt >= 0) {
            rt.SetField<std::int32_t>(token_card, "m_remainingCnt", cfg.initial_cnt);
        }
        if (!cfg.token_or_host_key.empty()) {
            rt.SetField<bool>(token_card, "m_hostIsAlive", false);
        }
    } catch (const std::exception& e) {
        report_.errors.push_back(std::string("OnTokenCardFetchDataFromPrefab: ") + e.what());
    }
}

void CustomInjector::OnCharacterBorn(Object* character) {
    if (!bound_runtime_ || !character || token_configs_.empty()) return;
    NotifyHostTokenCards(*bound_runtime_, character, token_configs_, /*spawned=*/true,
                         /*verify_character=*/false);
}

void CustomInjector::OnEntityFinish(Object* entity, std::int32_t /*reason*/) {
    if (!bound_runtime_ || !entity || token_configs_.empty()) return;
    NotifyHostTokenCards(*bound_runtime_, entity, token_configs_, /*spawned=*/false,
                         /*verify_character=*/true);
}

void CustomInjector::OnEnemyBorn(Object* enemy) {
    if (!bound_runtime_ || !enemy || enemy_configs_.empty()) return;
    auto& rt = *bound_runtime_;
    Object* edata = rt.Call(enemy, "get_data");
    if (!edata) return;
    Object* kobj = rt.GetField<Object*>(edata, "key");
    if (!kobj) return;
    const auto it = enemy_configs_.find(rt.ReadString(kobj));
    if (it == enemy_configs_.end()) return;
    const auto& cfg = it->second;

    SafeSetEnum(rt, enemy, "_sideTypeIndex", cfg.side_type_index);
    SafeSetEnum(rt, enemy, "_specificBlockMask", cfg.specific_block_mask);
    SafeSetField(rt, enemy, "_canNotExit", cfg.can_not_exit);
    SafeSetField(rt, enemy, "m_canNotExit", cfg.can_not_exit);

    if (cfg.not_count_in_total) {
        rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyDontCountAsFinished));
    }
    if (cfg.mark_unharmful) {
        rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyMarkUnharmful));
    }
    if (cfg.dont_log_in_stats) {
        rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyDontLogInEnemyStatsWhenFinished));
    }

    // SideTypeIndex: 0 -> ALLY(1), 1 -> ENEMY(2), 2 -> NEUTRAL(4)
    std::int32_t target_side = (cfg.side_type_index == 0) ? 1 : (cfg.side_type_index == 2 ? 4 : 2);
    const std::int32_t cur_side = UnboxOr<std::int32_t>(rt, rt.Call(enemy, "get_side"), 2);
    if (cur_side != target_side) {
        std::array<void*, 1> sargs{&target_side};
        rt.Call(enemy, rt.FindBoundMethod(native::MethodId::UnitSwitchSide), sargs);
        if (Object* bc = TrySingletonInstance(rt, "Torappu.Battle", "BattleController")) {
            if (Object* um = rt.Call(bc, "get_unitManager")) {
                std::array<void*, 1> uargs{enemy};
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerUnregister), uargs);
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerRegister), uargs);
            }
        }
    }
}

}  // namespace ark::engine
