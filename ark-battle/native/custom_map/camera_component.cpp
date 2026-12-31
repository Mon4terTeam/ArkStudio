#include "camera_component.h"

#include "custom_map_util.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"
#include "../unity_helpers.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::MethodId;
using native::Vector2;
using native::Vector3;

Object* GetCameraController(Runtime& rt) {
    auto* cc_cls = rt.TryFindClass("Torappu.Battle", "CameraController");
    if (!cc_cls) return nullptr;
    const auto* getter = rt.TryFindMethod(cc_cls, "get_instance", 0, true);
    return getter ? rt.Call(nullptr, getter) : nullptr;
}

Object* GetUIStateMachine(Runtime& rt) {
    auto* uic_cls = rt.TryFindClass("Torappu.Battle.UI", "UIController");
    if (!uic_cls) return nullptr;
    Object* uic = nullptr;
    if (rt.TryFindField(uic_cls, "s_instance")) {
        uic = rt.GetStaticField<Object*>(uic_cls, "s_instance");
    }
    if (!uic) {
        if (const auto* get_inst = rt.TryFindMethod(uic_cls, "get_instance", 0, true)) {
            uic = rt.Call(nullptr, get_inst);
        }
    }
    if (!uic || !ark::unity::IsAlive(rt, uic)) return nullptr;
    if (const auto* get_sm = rt.TryFindMethod(uic, "get_stateMachine", 0)) {
        return rt.Call(uic, get_sm);
    }
    if (rt.HasField(rt.GetObjectClass(uic), "m_stateMachine")) {
        return rt.GetFieldValue(uic, "m_stateMachine");
    }
    return nullptr;
}

std::int32_t ReadUIStateId(Runtime& rt, Object* sm) {
    if (!sm) return -1;
    if (const auto* get_cur = rt.TryFindMethod(sm, "get_currentStateId", 0)) {
        return UnboxOr<std::int32_t>(rt, rt.Call(sm, get_cur), -1);
    }
    if (rt.HasField(rt.GetObjectClass(sm), "<currentStateId>k__BackingField")) {
        return rt.GetField<std::int32_t>(sm, "<currentStateId>k__BackingField");
    }
    return -1;
}

bool HasNativeMoveCameraUIState(Runtime& rt, Object* sm) {
    if (!sm) return false;
    auto* sm_cls = rt.GetObjectClass(sm);
    if (!sm_cls || !rt.HasField(sm_cls, "m_states")) return false;
    Object* states = rt.GetFieldValue(sm, "m_states");
    if (!states) return false;
    std::int32_t key = 11;  // UIStateEnum.PLUGIN_0
    std::array<void*, 1> kargs{&key};
    if (!UnboxOr<bool>(rt, rt.Call(states, "ContainsKey", kargs), false)) {
        return false;
    }
    Object* node = rt.Call(states, "get_Item", kargs);
    if (!node) return false;
    auto* move_state_cls = rt.TryFindClass("Torappu.Battle.UI", "CommonCameraMoveState");
    return move_state_cls && rt.IsInstance(node, move_state_cls);
}

void MoveCameraWithoutUiState(Runtime& rt,
                              Object* cam_ctrl,
                              Object* plugin,
                              const Vector3& delta,
                              bool tween,
                              float duration) {
    if (!cam_ctrl) return;
    auto* cc_cls = rt.GetObjectClass(cam_ctrl);
    Object* main_cam = (cc_cls && rt.HasField(cc_cls, "_camera"))
                           ? rt.GetFieldValue(cam_ctrl, "_camera")
                           : nullptr;
    if (!main_cam) {
        if (const auto* get_cam = rt.TryFindMethod(cam_ctrl, "get_camera", 0)) {
            main_cam = rt.Call(cam_ctrl, get_cam);
        }
    }
    Object* fake_cam = (cc_cls && rt.HasField(cc_cls, "_fakeCamera"))
                           ? rt.GetFieldValue(cam_ctrl, "_fakeCamera")
                           : nullptr;

    const auto* get_lp = rt.FindBoundMethod(MethodId::TransformGetLocalPosition);
    const auto* set_lp = rt.FindBoundMethod(MethodId::TransformSetLocalPosition);
    const auto* kill_m = rt.FindBoundMethod(MethodId::DotweenKill);
    const auto* play_m = rt.FindBoundMethod(MethodId::DotweenPlay);

    const il2cpp::Method* do_local_move = nullptr;
    if (tween && duration > 0.01f) {
        if (auto* se_cls = rt.TryFindClass("DG.Tweening", "ShortcutExtensions", "DOTween")) {
            do_local_move = rt.TryFindMethod(se_cls, "DOLocalMove", 4, true);
        }
    }

    std::int32_t ease_val = 7;  // DG.Tweening.Ease.InOutQuad
    if (plugin) {
        if (const auto* get_ease = rt.TryFindMethod(plugin, "get_easeType", 0)) {
            ease_val = UnboxOr<std::int32_t>(rt, rt.Call(plugin, get_ease), 7);
        }
    }

    auto move_one = [&](Object* cam) {
        if (!cam || !ark::unity::IsAlive(rt, cam)) return;
        Object* tf = rt.Call(cam, "get_transform");
        if (!tf) return;

        bool complete = false;
        std::array<void*, 2> ka{tf, &complete};
        rt.Call(nullptr, kill_m, ka);

        const Vector3 cur_lp = UnboxOr<Vector3>(rt, rt.Call(tf, get_lp), Vector3{});
        Vector3 end_lp{cur_lp.x + delta.x, cur_lp.y + delta.y, cur_lp.z + delta.z};

        if (tween && duration > 0.01f && do_local_move) {
            float dur = duration;
            bool snapping = false;
            std::array<void*, 4> ma{tf, &end_lp, &dur, &snapping};
            if (Object* tw = rt.Call(nullptr, do_local_move, ma)) {
                if (auto* tw_cls = rt.GetObjectClass(tw)) {
                    if (rt.HasField(tw_cls, "easeType")) {
                        rt.SetField<std::int32_t>(tw, "easeType", ease_val);
                    }
                    if (rt.HasField(tw_cls, "isIndependentUpdate")) {
                        rt.SetField<bool>(tw, "isIndependentUpdate", true);
                    }
                }
                std::array<void*, 1> pa{tf};
                rt.Call(nullptr, play_m, pa);
                return;
            }
        }

        std::array<void*, 1> pa{&end_lp};
        rt.Call(tf, set_lp, pa);
    };

    move_one(main_cam);
    if (fake_cam && fake_cam != main_cam) {
        move_one(fake_cam);
    }

    if (const auto* upd_audio = rt.TryFindMethod(cam_ctrl, "UpdateAudioListener", 0)) {
        rt.Call(cam_ctrl, upd_audio);
    }
    if (plugin) {
        if (const auto* set_cpos = rt.TryFindMethod(plugin, "set_cameraPosition", 1)) {
            std::int32_t def_pos = 0;  // CameraController.CameraPosition.DEFAULT
            std::array<void*, 1> ca{&def_pos};
            rt.Call(plugin, set_cpos, ca);
        }
    }
}

// Safely invokes camera movement without disturbing UIController.stateMachine when:
//  1) tween == false (instant setup/teleport: avoids DoMoveCameraDirectly's unconditional
//     SwitchState(PLUGIN_0=11) + async 0s DOTween OnComplete -> SwitchState(PLAYING=2),
//     which otherwise kicks CooperateUIPlugin out of UICooperateBattleStartState before
//     SceneReadyRet emits 0x7D1 to call BattleController.StartGame()), OR
//  2) UIStateEnum.PLUGIN_0 (11) is unregistered (empty_scene) or owned by another game mode
//     such as CooperateUIPlugin.UI_STATE_BATTLE_START (11).
// Returns true if native CameraController.MoveCameraDirectly was invoked.
bool SafeMoveCameraDirectly(Runtime& rt,
                            Object* cam_ctrl,
                            Object* plugin,
                            const Vector3& delta,
                            bool tween,
                            float duration) {
    if (!cam_ctrl) return false;
    if (!tween || duration <= 0.01f) {
        MoveCameraWithoutUiState(rt, cam_ctrl, plugin, delta, false, 0.0f);
        return false;
    }

    Object* sm = GetUIStateMachine(rt);
    if (!HasNativeMoveCameraUIState(rt, sm)) {
        MoveCameraWithoutUiState(rt, cam_ctrl, plugin, delta, true, duration);
        return false;
    }

    const auto* move_dir = rt.TryFindMethod(cam_ctrl, "MoveCameraDirectly", 2);
    if (!move_dir) {
        MoveCameraWithoutUiState(rt, cam_ctrl, plugin, delta, true, duration);
        return false;
    }

    const std::int32_t prev_state_id = ReadUIStateId(rt, sm);

    Vector3 delta_arg = delta;
    bool tween_arg = tween;
    std::array<void*, 2> ma{&delta_arg, &tween_arg};
    rt.Call(cam_ctrl, move_dir, ma);

    if (sm && prev_state_id > 0) {
        const std::int32_t post_state_id = ReadUIStateId(rt, sm);
        if (post_state_id <= 0) {
            std::int32_t restore_id = (prev_state_id == 1) ? 1 : 2;  // BATTLE_START(1) or PLAYING(2)
            const auto* start_m = rt.TryFindMethod(sm, "Start", 1);
            if (!start_m) {
                if (auto* sm_base = rt.TryFindClass("Torappu", "StateMachine")) {
                    start_m = rt.TryFindMethod(sm_base, "Start", 1);
                }
            }
            if (start_m) {
                std::array<void*, 1> sa{&restore_id};
                rt.Call(sm, start_m, sa);
            }
        }
    }
    return true;
}

bool ReadLiveMapDimensions(Runtime& rt, std::int32_t& out_w, std::int32_t& out_h) {
    out_w = 0;
    out_h = 0;
    auto* map_cls = rt.TryFindClass("Torappu.Battle", "Map");
    if (!map_cls) return false;
    const auto* get_inst = rt.TryFindMethod(map_cls, "get_instance", 0, true);
    Object* map = get_inst ? rt.Call(nullptr, get_inst) : nullptr;
    if (!map || !ark::unity::IsAlive(rt, map)) return false;
    const auto* get_w = rt.TryFindMethod(map, "get_width", 0);
    const auto* get_h = rt.TryFindMethod(map, "get_height", 0);
    if (!get_w || !get_h) return false;
    out_w = UnboxOr<std::int32_t>(rt, rt.Call(map, get_w), 0);
    out_h = UnboxOr<std::int32_t>(rt, rt.Call(map, get_h), 0);
    return out_w > 0 && out_h > 0;
}

// Per-battle baseline localPosition of CameraController.get_camera().transform BEFORE any
// scripted_move offset is applied so every move computes exact delta `(base + target) - cur`
// with zero cumulative drift across multi-shot pans and live hot-rebuilds.
bool g_has_scripted_cam_base = false;
Vector3 g_scripted_cam_base_local{0.0f, 0.0f, 0.0f};
bool g_has_host_cam_base = false;
Vector3 g_host_cam_base_local{0.0f, 0.0f, 0.0f};
float g_host_cam_base_fov = 40.0f;
bool g_overrode_scripted_framing = false;

bool ReadBattleCameraLocalPos(Runtime& rt, Object* cam_ctrl, Vector3& out_pos,
                              float* out_fov = nullptr) {
    if (!cam_ctrl) return false;
    Object* cam = nullptr;
    if (const auto* get_cam = rt.TryFindMethod(cam_ctrl, "get_camera", 0)) {
        cam = rt.Call(cam_ctrl, get_cam);
    }
    if (!cam) {
        if (auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule")) {
            if (const auto* get_main = rt.TryFindMethod(cam_cls, "get_main", 0, true)) {
                cam = rt.Call(nullptr, get_main);
            }
        }
    }
    if (!cam) return false;
    Object* tf = rt.Call(cam, "get_transform");
    if (!tf) return false;
    const auto* get_lp = rt.TryFindMethod(tf, "get_localPosition", 0);
    if (!get_lp) return false;
    out_pos = UnboxOr<Vector3>(rt, rt.Call(tf, get_lp), Vector3{});
    if (out_fov) {
        if (const auto* get_fov = rt.TryFindMethod(cam, "get_fieldOfView", 0)) {
            *out_fov = UnboxOr<float>(rt, rt.Call(cam, get_fov), 40.0f);
        }
    }
    return true;
}

void CaptureHostCameraBaseline(Runtime& rt, Object* cam_ctrl) {
    if (g_has_host_cam_base) return;
    Vector3 base{};
    float fov = 40.0f;
    if (ReadBattleCameraLocalPos(rt, cam_ctrl, base, &fov)) {
        g_host_cam_base_local = base;
        g_host_cam_base_fov = fov;
        g_has_host_cam_base = true;
    }
}

void RestoreBattleCameraValues(Runtime& rt, Object* cam_ctrl,
                               bool restore_pos, const Vector3& pos,
                               bool restore_fov, float fov) {
    if (!cam_ctrl || (!restore_pos && !restore_fov)) return;
    auto* cc_cls = rt.GetObjectClass(cam_ctrl);
    Object* main_cam = (cc_cls && rt.HasField(cc_cls, "_camera"))
                           ? rt.GetFieldValue(cam_ctrl, "_camera")
                           : nullptr;
    if (!main_cam) {
        if (const auto* get_cam = rt.TryFindMethod(cam_ctrl, "get_camera", 0)) {
            main_cam = rt.Call(cam_ctrl, get_cam);
        }
    }
    Object* fake_cam = (cc_cls && rt.HasField(cc_cls, "_fakeCamera"))
                           ? rt.GetFieldValue(cam_ctrl, "_fakeCamera")
                           : nullptr;
    const auto* set_lp = rt.FindBoundMethod(MethodId::TransformSetLocalPosition);
    auto apply_one = [&](Object* cam) {
        if (!cam || !ark::unity::IsAlive(rt, cam)) return;
        if (restore_pos) {
            if (Object* tf = rt.Call(cam, "get_transform")) {
                Vector3 lp = pos;
                std::array<void*, 1> pa{&lp};
                rt.Call(tf, set_lp, pa);
            }
        }
        if (restore_fov) {
            if (const auto* set_fov = rt.TryFindMethod(cam, "set_fieldOfView", 1)) {
                float fv = fov;
                std::array<void*, 1> fva{&fv};
                rt.Call(cam, set_fov, fva);
            }
        }
    };
    apply_one(main_cam);
    if (fake_cam && fake_cam != main_cam) {
        apply_one(fake_cam);
    }
}

void EnsureScriptedCameraBaseline(Runtime& rt, Object* cam_ctrl) {
    if (g_has_scripted_cam_base) return;
    Vector3 base{};
    if (ReadBattleCameraLocalPos(rt, cam_ctrl, base)) {
        g_scripted_cam_base_local = base;
        g_has_scripted_cam_base = true;
    }
}

void AssignCameraControllerPlugin(Runtime& rt, Object* cam_ctrl, Object* plugin) {
    if (!cam_ctrl) return;
    auto* cc_cls = rt.GetObjectClass(cam_ctrl);
    if (const auto* set_plug = rt.TryFindMethod(cc_cls, "set_plugin", 1)) {
        std::array<void*, 1> sp_a{plugin};
        rt.Call(cam_ctrl, set_plug, sp_a);
        return;
    }
    if (rt.HasField(cc_cls, "<plugin>k__BackingField")) {
        SetRef(rt, cam_ctrl, "<plugin>k__BackingField", plugin);
    }
}

Object* LoadOfficialCameraPrefab(Runtime& rt,
                                 MapAssetLibrary& assets,
                                 std::string_view rel_dir,
                                 std::string_view ab_prefix,
                                 std::string_view asset_path) {
    auto* go_cls = rt.TryFindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
    Object* prefab = nullptr;
    const auto ab_path = assets.FindStreamingAbFile(rt, rel_dir, ab_prefix, ".ab");
    if (!ab_path.empty()) {
        const std::string ab_utf8 = PathToUtf8(ab_path);
        const std::string ab_low = ToLowerAscii(ab_utf8);
        const bool in_streaming = (ab_low.find("streamingassets") != std::string::npos);
        if (in_streaming) {
            prefab = assets.LoadBundleAsset(rt, ab_utf8, asset_path);
        } else if (Object* ab = assets.LoadBundle(rt, ab_utf8, false)) {
            Object* an = rt.NewString(asset_path);
            std::array<void*, 1> aa{an};
            prefab = rt.Call(ab, rt.FindBoundMethod(MethodId::AssetBundleLoadAsset), aa);
        }
    }
    if (prefab && (!go_cls || rt.IsInstance(prefab, go_cls))) {
        return prefab;
    }
    return nullptr;
}

void ApplyDraggableSettings(Runtime& rt,
                            Object* cam_ctrl,
                            Object* plugin,
                            const CameraComponentSpec& spec) {
    const std::int32_t vl = Clamp(spec.view_level, 0, 4);
    if (auto* bb_cls = rt.TryFindClass("Torappu", "Blackboard")) {
        if (const auto* parse_m = rt.TryFindMethod(cam_ctrl, "ParseCameraBasic", 1)) {
            Object* bb = rt.New(bb_cls, true);
            const auto* assign_f = rt.FindBoundMethod(MethodId::AssignBlackboardFloat);
            if (bb && assign_f) {
                Object* k_en = rt.NewString("enable_camera");
                float one = 1.0f;
                std::array<void*, 2> a1{k_en, &one};
                rt.Call(bb, assign_f, a1);

                Object* k_vl = rt.NewString("camera_view_level");
                float fvl = static_cast<float>(vl);
                std::array<void*, 2> a2{k_vl, &fvl};
                rt.Call(bb, assign_f, a2);

                std::array<void*, 1> pb_a{bb};
                rt.Call(cam_ctrl, parse_m, pb_a);
            }
        }
    }

    if (plugin) {
        if (const auto* upd_hull = rt.TryFindMethod(plugin, "UpdateHull", 0)) {
            rt.Call(plugin, upd_hull);
        }
    }

    if (spec.has_start_grid) {
        if (const auto* set_start = rt.TryFindMethod(cam_ctrl, "DoSetCameraStartPos", 1)) {
            Vector2 col_row{
                static_cast<float>(spec.start_grid[1]),
                static_cast<float>(spec.start_grid[0]),
            };
            std::array<void*, 1> sa{&col_row};
            rt.Call(cam_ctrl, set_start, sa);
        }
    }
}

void ApplyScriptedOriginOffset(Runtime& rt, Object* plugin, const std::array<float, 3>& off) {
    if (!plugin) return;
    auto* cls = rt.GetObjectClass(plugin);
    if (!cls) return;
    Vector3 v{off[0], off[1], off[2]};
    for (const char* fname : {"_originOffset", "originOffset", "m_cachedOffset"}) {
        if (rt.HasField(cls, fname)) {
            rt.SetField<Vector3>(plugin, fname, v);
        }
    }
}

}  // namespace

Vector3 ComputeCustomGridCameraLocalPos(std::int32_t map_width,
                                        std::int32_t map_height) noexcept {
    const std::int32_t w = (std::max)(1, map_width);
    const std::int32_t h = (std::max)(1, map_height);
    // Exact canonical Torappu.Battle.Consts.CAMERA_VIEWS tiers (FOV 40 deg, pitch -30 deg, 16:9):
    if (w <= 11 && h <= 7) {
        return Vector3{0.0f, -4.81f, -7.76f};   // CameraViewLevel.DEFAULT (0)
    }
    if (w <= 12 && h <= 8) {
        return Vector3{0.0f, -5.60f, -8.92f};   // CameraViewLevel.MAX (1)
    }
    if (w <= 13 && h <= 9) {
        return Vector3{0.0f, -6.10f, -9.78f};   // CameraViewLevel.ULTIMATE (3)
    }
    if (w <= 15 && h <= 11) {
        return Vector3{0.0f, -7.96f, -12.58f};  // CameraViewLevel.UP (4)
    }
    // Larger custom grids (>15x11) scale smoothly along the exact CAMERA_VIEWS ray (y = 0.631 * z).
    const float scale = (std::max)(static_cast<float>(w) / 15.0f, static_cast<float>(h) / 11.0f);
    const float z = -12.58f * scale;
    const float y = 0.631f * z;
    return Vector3{0.0f, y, z};
}

Vector3 ResolveCameraDefaultViewPos(const CameraComponentSpec& spec,
                                    std::int32_t map_width,
                                    std::int32_t map_height) noexcept {
    switch (spec.view_mode) {
        case CameraViewMode::Default:  return Vector3{0.0f, -4.81f, -7.76f};
        case CameraViewMode::Medium:   return Vector3{0.0f, -5.08f, -8.04f};
        case CameraViewMode::Max:      return Vector3{0.0f, -5.60f, -8.92f};
        case CameraViewMode::Ultimate: return Vector3{0.0f, -6.10f, -9.78f};
        case CameraViewMode::Up:       return Vector3{0.0f, -7.96f, -12.58f};
        case CameraViewMode::Custom:
            return Vector3{spec.view_pos[0], spec.view_pos[1], spec.view_pos[2]};
        case CameraViewMode::Auto:
        default:
            return ComputeCustomGridCameraLocalPos(map_width, map_height);
    }
}

bool ApplyCustomGridCameraFraming(Runtime& rt,
                                  const CustomMapConfig& cfg,
                                  std::int32_t map_width,
                                  std::int32_t map_height) {
    const auto& spec = cfg.components.camera;
    const bool has_explicit_view = (spec.view_mode != CameraViewMode::Auto);
    const bool has_explicit_fov = spec.has_fov;
    const bool is_static_custom = cfg.enabled && (spec.type == CameraComponentType::None);

    // For static custom maps (type == None): always frame (Auto or explicit preset/custom) and
    // restore canonical FOV 40.0 when no explicit fov override is set (idempotent on hot-rebuild).
    // For ScriptedMove / Draggable, or native official stages (cfg.enabled == false):
    // apply ONLY when the user explicitly overrode view_mode != Auto or fov.
    const bool apply_pos = is_static_custom || has_explicit_view;
    const bool apply_fov = is_static_custom || has_explicit_fov;
    if (!apply_pos && !apply_fov) {
        return false;
    }
    if (apply_pos && !has_explicit_view && (map_width <= 0 || map_height <= 0)) {
        return false;
    }

    Object* cam_ctrl = GetCameraController(rt);
    if (!cam_ctrl || !ark::unity::IsAlive(rt, cam_ctrl)) {
        return false;
    }

    // Keep CameraController enabled so Focus / SideBy / ShakeCamera / 16:9<->4:3 aspect adaptation
    // remain 100% native. Update _camera and _fakeCamera localPosition directly (exact behavior of
    // CameraController.SetCameraDefaultView(Vector3) at 0x1806F5920, which shares a 1-arg name with
    // SetCameraDefaultView(CameraViewLevel)).
    bool en = true;
    std::array<void*, 1> ea{&en};
    rt.Call(cam_ctrl, rt.FindBoundMethod(MethodId::BehaviourSetEnabled), ea);

    const Vector3 target_local = apply_pos
                                     ? ResolveCameraDefaultViewPos(spec, map_width, map_height)
                                     : Vector3{};
    const float clamped_fov = has_explicit_fov ? Clamp(spec.fov, 20.0f, 65.0f) : 40.0f;
    const auto* set_lp = rt.FindBoundMethod(MethodId::TransformSetLocalPosition);

    auto apply_to_cam = [&](Object* cam) -> bool {
        if (!cam || !ark::unity::IsAlive(rt, cam)) return false;
        bool updated = false;
        if (apply_pos) {
            if (Object* tf = rt.Call(cam, "get_transform")) {
                Vector3 lp = target_local;
                std::array<void*, 1> pa{&lp};
                rt.Call(tf, set_lp, pa);
                updated = true;
            }
        }
        if (apply_fov) {
            if (const auto* set_fov = rt.TryFindMethod(cam, "set_fieldOfView", 1)) {
                float fv = clamped_fov;
                std::array<void*, 1> fva{&fv};
                rt.Call(cam, set_fov, fva);
                updated = true;
            }
        }
        if (const auto* get_far = rt.TryFindMethod(cam, "get_farClipPlane", 0)) {
            const float cur_far = UnboxOr<float>(rt, rt.Call(cam, get_far), 0.0f);
            if (cur_far < 180.0f) {
                if (const auto* set_far = rt.TryFindMethod(cam, "set_farClipPlane", 1)) {
                    float new_far = 180.0f;
                    std::array<void*, 1> fa{&new_far};
                    rt.Call(cam, set_far, fa);
                }
            }
        }
        return updated;
    };

    auto* cc_cls = rt.GetObjectClass(cam_ctrl);
    Object* main_cam = (cc_cls && rt.HasField(cc_cls, "_camera"))
                           ? rt.GetFieldValue(cam_ctrl, "_camera")
                           : nullptr;
    if (!main_cam) {
        if (const auto* get_cam = rt.TryFindMethod(cam_ctrl, "get_camera", 0)) {
            main_cam = rt.Call(cam_ctrl, get_cam);
        }
    }
    Object* fake_cam = (cc_cls && rt.HasField(cc_cls, "_fakeCamera"))
                           ? rt.GetFieldValue(cam_ctrl, "_fakeCamera")
                           : nullptr;

    const bool applied_main = apply_to_cam(main_cam);
    bool applied_fake = false;
    if (fake_cam && fake_cam != main_cam) {
        applied_fake = apply_to_cam(fake_cam);
    }

    if (applied_main || applied_fake) {
        if (const auto* upd_audio = rt.TryFindMethod(cam_ctrl, "UpdateAudioListener", 0)) {
            rt.Call(cam_ctrl, upd_audio);
        }
        return true;
    }
    return false;
}

void AttachCameraComponent(Runtime& rt,
                           const CustomMapConfig& cfg,
                           MapAssetLibrary& assets,
                           il2cpp::ScopedUnityObject& io_plugin_go,
                           CameraComponentStats& io_stats) {
    io_stats.type = cfg.components.camera.type;
    if (!cfg.enabled) {
        return;
    }
    if (cfg.components.camera.type == CameraComponentType::None) {
        if (io_plugin_go) {
            DetachCameraComponent(&rt, io_plugin_go);
        }
        if (Object* cam_ctrl_none = GetCameraController(rt)) {
            CaptureHostCameraBaseline(rt, cam_ctrl_none);
        }
        g_overrode_scripted_framing = false;
        std::int32_t mw = 0;
        std::int32_t mh = 0;
        ReadLiveMapDimensions(rt, mw, mh);
        if (ApplyCustomGridCameraFraming(rt, cfg, mw, mh)) {
            const Vector3 pos = ResolveCameraDefaultViewPos(cfg.components.camera, mw, mh);
            io_stats.auto_framed = true;
            io_stats.default_view_pos = {pos.x, pos.y, pos.z};
        }
        return;
    }

    Object* cam_ctrl = GetCameraController(rt);
    if (!cam_ctrl) return;

    auto* plug_cls = rt.TryFindClass("Torappu.Battle", "CameraController+Plugin");
    auto* drag_cls = rt.TryFindClass("Torappu.Battle", "DraggableCameraPlugin");
    auto* move_cls = rt.TryFindClass("Torappu.Battle.UI", "CommonCameraMovePlugin");
    if (!plug_cls) return;

    Object* cur_plugin = nullptr;
    if (const auto* get_plug = rt.TryFindMethod(cam_ctrl, "get_plugin", 0)) {
        cur_plugin = rt.Call(cam_ctrl, get_plug);
    }

    if (cur_plugin) {
        const bool want_drag = (cfg.components.camera.type == CameraComponentType::Draggable);
        const bool want_move = (cfg.components.camera.type == CameraComponentType::ScriptedMove);
        const bool is_drag = drag_cls && rt.IsInstance(cur_plugin, drag_cls);
        const bool is_move = move_cls && rt.IsInstance(cur_plugin, move_cls);
        if ((want_drag && is_drag) || (want_move && is_move)) {
            if (is_drag) {
                if (const auto* upd = rt.TryFindMethod(cur_plugin, "UpdateHull", 0)) {
                    rt.Call(cur_plugin, upd);
                }
            }
            io_stats.attached = true;
            return;
        }
        if (io_plugin_go) {
            DetachCameraComponent(&rt, io_plugin_go);
        }
    }

    Object* prefab = nullptr;
    if (cfg.components.camera.type == CameraComponentType::Draggable) {
        prefab = LoadOfficialCameraPrefab(
            rt, assets, "ui/sandboxv2", "[uc]common.",
            "dyn/ui/sandboxv2/[uc]common/battle/sandbox_battle_camera_plugin.prefab");
    } else if (cfg.components.camera.type == CameraComponentType::ScriptedMove) {
        prefab = LoadOfficialCameraPrefab(
            rt, assets, "ui/levelrelatedcameraplugin", "act55side_camera_move_plugin.",
            "dyn/ui/levelrelatedcameraplugin/act55side_camera_move_plugin.prefab");
        if (!prefab) {
            prefab = LoadOfficialCameraPrefab(
                rt, assets, "ui/levelrelatedcameraplugin", "common_camera_move_plugin.",
                "dyn/ui/levelrelatedcameraplugin/common_camera_move_plugin.prefab");
        }
    }

    if (!prefab) {
        assets.RecordWarning(
            std::string("CameraComponent: Failed to load prefab for camera.type=") +
            CameraComponentTypeName(cfg.components.camera.type));
        return;
    }

    Object* cam_tf = rt.Call(cam_ctrl, "get_transform");
    if (!cam_tf) return;

    bool world_stays = false;
    std::array<void*, 3> ia{prefab, cam_tf, &world_stays};
    Object* inst_go = rt.Call(nullptr, rt.FindBoundMethod(MethodId::InstantiateUnderParent), ia);
    if (!inst_go) return;

    io_plugin_go.Reset(rt, inst_go);

    Object* plug_t = rt.ClassTypeObject(plug_cls);
    std::array<void*, 1> gc_a{plug_t};
    Object* plugin = rt.Call(inst_go, rt.FindBoundMethod(MethodId::GetComponent), gc_a);
    if (!plugin) {
        io_plugin_go.Reset(&rt);
        return;
    }

    const auto& spec = cfg.components.camera;
    auto* pcls = rt.GetObjectClass(plugin);
    if (spec.type == CameraComponentType::ScriptedMove) {
        if (pcls && rt.HasField(pcls, "move_time")) {
            rt.SetField<float>(plugin, "move_time", spec.move_time);
        }
        ApplyScriptedOriginOffset(rt, plugin, spec.origin_offset);
    }

    if (const auto* on_create = rt.TryFindMethod(plugin, "OnCreate", 1)) {
        std::array<void*, 1> oc_a{cam_ctrl};
        rt.Call(plugin, on_create, oc_a);
    }
    AssignCameraControllerPlugin(rt, cam_ctrl, plugin);

    if (spec.type == CameraComponentType::Draggable) {
        const bool is_drag = drag_cls && rt.IsInstance(plugin, drag_cls);
        if (is_drag) {
            if (const auto* upd = rt.TryFindMethod(plugin, "UpdateHull", 0)) {
                rt.Call(plugin, upd);
            }
        }
        ApplyDraggableSettings(rt, cam_ctrl, is_drag ? plugin : nullptr, spec);
    } else if (spec.type == CameraComponentType::ScriptedMove) {
        CaptureHostCameraBaseline(rt, cam_ctrl);
        // Optional explicit baseline framing override (only when view_mode != Auto or has_fov;
        // leaves fresh Auto baseline 100% untouched for maps like leizi2_mirrorlake_arena,
        // while keeping warm-player Reset-to-Auto idempotent on live hot-rebuild).
        if (spec.view_mode != CameraViewMode::Auto || spec.has_fov) {
            if (g_overrode_scripted_framing && g_has_host_cam_base) {
                RestoreBattleCameraValues(
                    rt, cam_ctrl,
                    spec.view_mode == CameraViewMode::Auto, g_host_cam_base_local,
                    !spec.has_fov, g_host_cam_base_fov);
            }
            std::int32_t mw = 0;
            std::int32_t mh = 0;
            ReadLiveMapDimensions(rt, mw, mh);
            if (ApplyCustomGridCameraFraming(rt, cfg, mw, mh)) {
                g_overrode_scripted_framing = true;
                io_stats.auto_framed = true;
                if (spec.view_mode != CameraViewMode::Auto) {
                    const Vector3 pos = ResolveCameraDefaultViewPos(spec, mw, mh);
                    g_scripted_cam_base_local = pos;
                    g_has_scripted_cam_base = true;
                    io_stats.default_view_pos = {pos.x, pos.y, pos.z};
                } else if (g_has_host_cam_base) {
                    g_scripted_cam_base_local = g_host_cam_base_local;
                    g_has_scripted_cam_base = true;
                }
            }
        } else if (g_overrode_scripted_framing && g_has_host_cam_base) {
            RestoreBattleCameraValues(
                rt, cam_ctrl, true, g_host_cam_base_local, true, g_host_cam_base_fov);
            g_scripted_cam_base_local = g_host_cam_base_local;
            g_has_scripted_cam_base = true;
            g_overrode_scripted_framing = false;
        }
        EnsureScriptedCameraBaseline(rt, cam_ctrl);
        Vector3 target{spec.origin_offset[0], spec.origin_offset[1], spec.origin_offset[2]};
        Vector3 cur_local{};
        Vector3 delta = target;
        if (g_has_scripted_cam_base && ReadBattleCameraLocalPos(rt, cam_ctrl, cur_local)) {
            delta = Vector3{
                (g_scripted_cam_base_local.x + target.x) - cur_local.x,
                (g_scripted_cam_base_local.y + target.y) - cur_local.y,
                (g_scripted_cam_base_local.z + target.z) - cur_local.z,
            };
        }
        const float mag = std::abs(delta.x) + std::abs(delta.y) + std::abs(delta.z);
        if (mag > 1e-4f) {
            SafeMoveCameraDirectly(rt, cam_ctrl, plugin, delta, false, 0.0f);
        }
        if (pcls && rt.HasField(pcls, "m_cachedOffset")) {
            rt.SetField<Vector3>(plugin, "m_cachedOffset", target);
        }
    }

    io_stats.attached = true;
    io_stats.spawned = true;
}

void ResetCameraBaseline() noexcept {
    g_has_scripted_cam_base = false;
    g_scripted_cam_base_local = Vector3{0.0f, 0.0f, 0.0f};
    g_has_host_cam_base = false;
    g_host_cam_base_local = Vector3{0.0f, 0.0f, 0.0f};
    g_host_cam_base_fov = 40.0f;
    g_overrode_scripted_framing = false;
}

void DetachCameraComponent(Runtime* rt, il2cpp::ScopedUnityObject& io_plugin_go) noexcept {
    if (!io_plugin_go) return;
    if (rt) {
        try {
            if (Object* inst_go = io_plugin_go.Get()) {
                if (Object* cam_ctrl = GetCameraController(*rt)) {
                    if (const auto* get_plug = rt->TryFindMethod(cam_ctrl, "get_plugin", 0)) {
                        if (Object* cur = rt->Call(cam_ctrl, get_plug)) {
                            if (const auto* get_go = rt->TryFindMethod(cur, "get_gameObject", 0)) {
                                if (rt->Call(cur, get_go) == inst_go) {
                                    AssignCameraControllerPlugin(*rt, cam_ctrl, nullptr);
                                }
                            }
                        }
                    }
                }
            }
        } catch (...) {}
        io_plugin_go.Reset(rt);
        return;
    }
    io_plugin_go.Detach();
}

bool ExecuteCameraMove(Runtime& rt,
                       const CameraComponentSpec& cam_cfg,
                       std::int32_t map_width,
                       std::int32_t map_height,
                       bool has_offset,
                       const std::array<float, 3>& offset,
                       bool has_target_grid,
                       const std::array<std::int32_t, 2>& target_grid,
                       float duration,
                       bool tween) {
    Object* cam_ctrl = GetCameraController(rt);
    if (!cam_ctrl) return false;
    Object* plugin = nullptr;
    if (const auto* get_plug = rt.TryFindMethod(cam_ctrl, "get_plugin", 0)) {
        plugin = rt.Call(cam_ctrl, get_plug);
    }

    Vector3 target{0.0f, 0.0f, 0.0f};
    if (has_offset) {
        target = Vector3{offset[0], offset[1], offset[2]};
    } else if (has_target_grid && map_width > 0 && map_height > 0) {
        target = Vector3{
            static_cast<float>(target_grid[1]) - static_cast<float>(map_width - 1) * 0.5f,
            static_cast<float>(target_grid[0]) - static_cast<float>(map_height - 1) * 0.5f,
            0.0f,
        };
    }

    auto* move_cls = rt.TryFindClass("Torappu.Battle.UI", "CommonCameraMovePlugin");
    auto* drag_cls = rt.TryFindClass("Torappu.Battle", "DraggableCameraPlugin");

    if (plugin && move_cls && rt.IsInstance(plugin, move_cls)) {
        auto* pcls = rt.GetObjectClass(plugin);
        const bool has_mt = pcls && rt.HasField(pcls, "move_time");
        const float eff_dur = (duration > 0.01f) ? duration : cam_cfg.move_time;
        const bool tw = tween && (eff_dur > 0.01f);
        EnsureScriptedCameraBaseline(rt, cam_ctrl);
        Vector3 cur_local{};
        Vector3 cmd_delta = target;
        if (g_has_scripted_cam_base && ReadBattleCameraLocalPos(rt, cam_ctrl, cur_local)) {
            cmd_delta = Vector3{
                (g_scripted_cam_base_local.x + target.x) - cur_local.x,
                (g_scripted_cam_base_local.y + target.y) - cur_local.y,
                (g_scripted_cam_base_local.z + target.z) - cur_local.z,
            };
        } else if (pcls) {
            for (const char* fname : {"m_cachedOffset", "_originOffset", "originOffset"}) {
                if (rt.HasField(pcls, fname)) {
                    const Vector3 cur_off = rt.GetField<Vector3>(plugin, fname);
                    cmd_delta = Vector3{target.x - cur_off.x, target.y - cur_off.y, target.z - cur_off.z};
                    break;
                }
            }
        }
        const float mag = std::abs(cmd_delta.x) + std::abs(cmd_delta.y) + std::abs(cmd_delta.z);
        bool used_native = false;
        if (mag > 1e-4f) {
            if (has_mt) rt.SetField<float>(plugin, "move_time", tw ? eff_dur : 0.0f);
            used_native = SafeMoveCameraDirectly(rt, cam_ctrl, plugin, cmd_delta, tw, eff_dur);
            if (!tw && has_mt) rt.SetField<float>(plugin, "move_time", cam_cfg.move_time);
        }
        if ((!tw || !used_native) && pcls && rt.HasField(pcls, "m_cachedOffset")) {
            rt.SetField<Vector3>(plugin, "m_cachedOffset", target);
        }
        return true;
    }

    if (plugin && drag_cls && rt.IsInstance(plugin, drag_cls)) {
        if (has_target_grid && !has_offset) {
            if (const auto* set_start = rt.TryFindMethod(cam_ctrl, "DoSetCameraStartPos", 1)) {
                Vector2 col_row{
                    static_cast<float>(target_grid[1]),
                    static_cast<float>(target_grid[0]),
                };
                std::array<void*, 1> sa{&col_row};
                rt.Call(cam_ctrl, set_start, sa);
            }
        } else {
            Vector2 req{target.x, target.y};
            Vector2 clamped = req;
            if (const auto* in_hull = rt.TryFindMethod(plugin, "GetPosInHull", 1)) {
                std::array<void*, 1> ha{&req};
                clamped = UnboxOr<Vector2>(rt, rt.Call(plugin, in_hull, ha), req);
            }
            Vector3 cur{};
            if (const auto* get_pos = rt.TryFindMethod(cam_ctrl, "GetCameraPos", 0)) {
                cur = UnboxOr<Vector3>(rt, rt.Call(cam_ctrl, get_pos), Vector3{});
            }
            if (const auto* upd_pos = rt.TryFindMethod(cam_ctrl, "UpdateCameraControllerPos", 1)) {
                Vector3 dst{clamped.x, clamped.y, cur.z};
                std::array<void*, 1> ua{&dst};
                rt.Call(cam_ctrl, upd_pos, ua);
            }
        }
        return true;
    }

    if (const auto* upd_pos = rt.TryFindMethod(cam_ctrl, "UpdateCameraControllerPos", 1)) {
        std::array<void*, 1> ua{&target};
        rt.Call(cam_ctrl, upd_pos, ua);
        return true;
    }
    return false;
}

bool ExecuteCameraShake(Runtime& rt, float duration, float intensity) {
    Object* cam_ctrl = GetCameraController(rt);
    if (!cam_ctrl) return false;
    const auto* shake_m = rt.TryFindMethod(cam_ctrl, "ShakeCamera", 4);
    if (!shake_m) return false;
    float dur = (std::max)(0.05f, duration);
    Vector3 strength{intensity, intensity, 0.0f};
    std::int32_t vibrato = 12;
    float randomness = 90.0f;
    std::array<void*, 4> sa{&dur, &strength, &vibrato, &randomness};
    rt.Call(cam_ctrl, shake_m, sa);
    return true;
}

}  // namespace ark::engine::custom_map
