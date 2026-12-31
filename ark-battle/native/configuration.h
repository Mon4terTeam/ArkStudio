#pragma once

#include "native_bindings.h"
#include "native_util.h"

#include <cstdint>
#include <filesystem>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace ark {

struct ModuleInput {
    std::string id;
    std::int32_t level;
};

struct BattleMasterInput {
    std::string id;
    std::int32_t level;
};

struct OperatorInput {
    std::string id;
    std::string base_id;
    std::string template_id;
    std::string skin_id;
    std::string skill_id;
    std::int32_t phase;
    std::int32_t level;
    std::int32_t potential_rank;
    std::int32_t favor_battle_phase;
    std::int32_t skill_index;
    std::int32_t skill_level;
    std::optional<ModuleInput> module;
    std::vector<BattleMasterInput> battle_masters;
};

struct BlackboardValueInput {
    std::string key;
    float value;
    std::optional<std::string> value_string;
};

using LevelGridPosition = native::GridPosition;

struct RelicInput {
    std::string id;
    std::int32_t layer;
};

struct CharacterBuffInput {
    std::string id;
    std::vector<std::string> operators;
    std::vector<std::size_t> operator_indices;
};

struct RandomTargetInput {
    std::string feature_key;
    std::vector<std::string> operators;
    std::vector<std::size_t> operator_indices;
    std::int32_t relic_index;
    std::int32_t feature_index;
};

struct ScrapInventoryInput {
    std::int32_t count;
    std::int32_t limit;
    std::optional<std::int32_t> value;
};

struct TopicEntryInput {
    std::optional<ScrapInventoryInput> scrap_inventory;
    std::string wind_direction;
};

struct EntryStateInput {
    std::vector<std::string> emergency_operators;
    std::vector<CharacterBuffInput> char_buffs;
    std::vector<RandomTargetInput> random_targets;
    std::set<std::string> special_enemy_events;
    std::optional<std::int32_t> initial_cost;
    struct Box {
        std::string type;
        std::string source_level_id;
        std::string source_field;
        std::string source_alias;
        std::string branch_id;
        std::int32_t row;
        std::int32_t col;
    };
    std::optional<std::vector<Box>> boxes;
    std::set<std::string> replaced_box_types;
};

struct GeneratedEffectInput {
    std::string key;
    std::vector<BlackboardValueInput> blackboard;
    std::optional<std::string> enemy_db_id;
};

struct GeneratedEffectsInput {
    std::vector<GeneratedEffectInput> outer_buffs;
    std::vector<GeneratedEffectInput> runes;
    bool original_entry = false;
};

struct RuneSelectorInput {
    std::vector<std::pair<std::string, std::int32_t>> integer_fields;
    std::vector<std::pair<std::string, std::uint8_t>> byte_fields;
    std::vector<std::pair<std::string, std::optional<std::vector<std::string>>>> filters;
};

struct RuneInput {
    std::string key;
    std::vector<BlackboardValueInput> blackboard;
    std::optional<RuneSelectorInput> selector;
};

struct PackedRuneInput {
    std::optional<std::string> id;
    float points = 0;
    std::optional<std::string> mutex_group_key;
    std::optional<std::string> description;
    std::vector<RuneInput> runes;
};

struct TemporaryOperatorInput {
    OperatorInput character;
    std::int32_t player_instance_id;
};

struct SandboxLevelOptions {
    std::optional<std::int32_t> character_limit;
    std::optional<std::int32_t> max_life_point;
    std::optional<std::int32_t> initial_cost;
    std::optional<std::int32_t> max_cost;
    std::optional<float> cost_increase_time;
    std::optional<float> move_multiplier;
    std::optional<float> max_play_time;
    std::optional<bool> is_training_level;
};

struct SandboxTileOverride {
    std::int32_t row = 0;
    std::int32_t col = 0;
    std::optional<std::string> tile_key;
    std::optional<std::int32_t> height_type;
    std::optional<std::int32_t> buildable_type;
    std::optional<std::int32_t> passable_mask;
};

struct SandboxGlobalBuffInput {
    std::string prefab_key;
    std::vector<BlackboardValueInput> blackboard;
    std::optional<std::string> override_camera_effect;
    bool pass_profession_mask_flag = false;
};

struct SandboxAutoChessConfig {
    bool enabled = false;
    std::string activity_id = "act3autochess";
    std::string version_id = "V3_1";
    std::string mode_id = "mode_single_1";
    std::string scene_id = "local_scene_1";
    std::string server_address = "127.0.0.1:19800";
    std::string server_token = "local";
    std::string player_uid = "arkstudio_p0";
    std::string skin_id = "ac_n_initial";
    bool enable_multi_player = false;
    std::int64_t sync_timestamp = 1798588800;
};

struct SandboxCooperateConfig {
    bool enabled = false;
    std::string activity_id = "act2multi";
    std::string scene_id = "local_coop_1";
    std::string server_address = "127.0.0.1:19200";
    std::string server_token = "coop_token";
    std::string player_uid = "100001";
    std::string partner_uid = "100002";
    std::string player_nick = "Player 1";
    std::string partner_nick = "Player 2";
    std::string player_avatar_type = "ICON";
    std::string player_avatar_id = "avatar_def_01";
    std::string partner_avatar_type = "ICON";
    std::string partner_avatar_id = "avatar_def_02";
    std::int32_t player_side = 1;  // 1 = SIDE_A, 2 = SIDE_B
    std::vector<OperatorInput> partner_operators;
    std::int64_t sync_timestamp = 1798588800;
    bool shared_cost = false;
    bool shared_deploy_limit = false;
};

struct SandboxConfig {
    bool enabled = false;
    std::string game_mode = "DEFAULT";
    std::string game_tag;
    std::optional<std::int32_t> stage_type;
    std::optional<std::string> scene_name;
    std::optional<std::string> external_scene_bundle;
    std::vector<std::string> external_dep_bundles;
    std::optional<std::string> custom_level_json_path;
    bool is_practise = true;
    bool submit_predefined_slots = false;
    bool fast_opening = false;
    SandboxLevelOptions level_options;
    std::vector<SandboxTileOverride> tile_overrides;
    std::vector<SandboxGlobalBuffInput> global_buffs;
    bool replace_global_buffs = false;
    std::string post_level_lua;
    std::string pre_battle_lua;
    std::string custom_manifest_json;
    std::filesystem::path custom_manifest_dir;
    std::string custom_map_json;
    SandboxAutoChessConfig autochess;
    SandboxCooperateConfig cooperate;
};

struct BattleConfiguration {
    std::string topic_id;
    std::string material_version;
    std::string source_manifest_sha256;
    std::string snapshot_sha256;
    std::string source_json;
    std::string config_sha256;
    std::string catalog_sha256;
    std::string stage_id;
    std::string stage_name;
    std::string stage_code;
    std::string level_id;
    std::int32_t difficulty = 1;
    std::int32_t node_type = 0;
    std::vector<OperatorInput> operators;
    std::int32_t seed = 123456;
    std::int32_t hp = 10;
    std::int32_t max_hp = 10;
    std::int32_t shield = 0;
    std::int32_t gold = 0;
    std::int32_t remain_population = 0;
    std::vector<RelicInput> relics;
    std::optional<RelicInput> squad;
    std::vector<GeneratedEffectInput> topic_outer_buffs;
    std::vector<TemporaryOperatorInput> temporary_operators;
    std::vector<std::pair<std::string, float>> enemy_hp_ratios;
    EntryStateInput entry;
    TopicEntryInput topic_entry;
    std::optional<GeneratedEffectsInput> generated_effects;
    std::optional<std::vector<PackedRuneInput>> rune_packages;
    SandboxConfig sandbox;
};

// 版本身份固定；仅空闲时接受已验证的新增文件，不替换已有内容。
struct PreparedResources {
    std::string material_version;
    std::optional<std::filesystem::path> scene_pairs_output;
    std::string manifest_name;
    std::string manifest_format;
    std::filesystem::path state_root;
    std::filesystem::path resource_root;
    std::string store_id;
    std::string source_manifest_sha256;
    std::string catalog_sha256;
    std::set<std::string> paths;
    std::set<std::string> initial_snapshots;
    std::map<std::string, std::string> file_hashes;
};

struct DevChannelOptions {
    bool enable_commands = false;
    bool enable_diagnostics = false;
    std::uint16_t tcp_port = 0;
    bool pause_on_start = false;
};

// 只读取固定输入快照；语义校验和目录解析由宿主配置模块负责。
BattleConfiguration ReadBattleConfiguration(const std::filesystem::path& path);
std::filesystem::path ConfigurationPathFromCommandLine(const std::filesystem::path& launch_directory);
std::filesystem::path RecordsPathFromCommandLine(const std::filesystem::path& launch_directory);
DevChannelOptions DevChannelOptionsFromCommandLine();
PreparedResources ReadPreparedResources(const std::filesystem::path& path,
                                        const std::filesystem::path& data_directory,
                                        void* log = nullptr);
BattleConfiguration ReadPreparedBattle(const std::filesystem::path& record,
                                       const PreparedResources& resources);
PreparedResources ExtendPreparedResources(const std::filesystem::path& record,
                                          const std::filesystem::path& data_directory,
                                          const PreparedResources& current);
std::string FileSha256(const std::filesystem::path& path);
std::string PeImageSha256(const std::filesystem::path& path);
std::string CachedPeImageSha256(const std::filesystem::path& path);
// 在加载原版程序集之前，核对本接入实际支持的二进制与元数据。
void VerifyRuntimeFiles(const std::filesystem::path& runtime_directory);
std::string TextSha256(std::string_view text);

}  // namespace ark
