#include "bootstrap.h"

#include "battle.h"
#include "battle_deployment.h"
#include "battle_dev_channel.h"
#include "battle_diagnostics.h"
#include "battle_hooks.h"
#include "battle_tracer.h"
#include "configuration.h"
#include "custom_ep_system.h"
#include "custom_map/custom_map_system.h"
#include "custom_runtime.h"
#include "custom_stage_system.h"
#include "il2cpp.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "native_util.h"
#include "protocol.h"
#include "script_engine.h"
#include "standard_compat.h"

#include <MinHook.h>
#include <nlohmann/json.hpp>
#include <windowsx.h>

#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>

namespace ark {
namespace {

struct KeyboardPreference {
    std::string_view name;
    const wchar_t* registry_name;
    std::string value;
};

void LoadKeyboardPreference(HANDLE log, KeyboardPreference& preference) {
    // 固定版 Unity PlayerPrefs 使用带终止空字节的 UTF-8 REG_BINARY 字符串。
    constexpr wchar_t official_preferences[] = L"Software\\HyperGryph\\Arknights";
    DWORD bytes = 0;
    auto result = RegGetValueW(HKEY_CURRENT_USER, official_preferences, preference.registry_name,
                               RRF_RT_REG_BINARY, nullptr, nullptr, &bytes);
    if (result == ERROR_FILE_NOT_FOUND || result == ERROR_PATH_NOT_FOUND) return;
    if (result == ERROR_SUCCESS && bytes > 1 && bytes <= 1024 * 1024) {
        std::string value(bytes, '\0');
        result = RegGetValueW(HKEY_CURRENT_USER, official_preferences, preference.registry_name,
                              RRF_RT_REG_BINARY, nullptr, value.data(), &bytes);
        if (result == ERROR_SUCCESS && bytes > 1 && value[bytes - 1] == '\0') {
            value.resize(bytes - 1);
            if (value.find('\0') == std::string::npos &&
                MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(),
                                    static_cast<int>(value.size()), nullptr, 0) != 0 &&
                nlohmann::json::accept(value)) {
                preference.value = std::move(value);
                return;
            }
        }
    }
    PlayerLog(log, "keyboard_preference_unavailable key=" + std::string(preference.name) +
        " reason=" + (result == ERROR_SUCCESS ? "invalid_data" : std::to_string(result)));
}

void CheckHook(MH_STATUS status, const char* operation) {
    if (status != MH_OK) {
        throw std::runtime_error(std::string(operation) + ": " + MH_StatusToString(status));
    }
}

}  // namespace

void PlayerLog(HANDLE log, std::string_view message) {
    DWORD written = 0;
    WriteFile(log, message.data(), static_cast<DWORD>(message.size()), &written, nullptr);
    WriteFile(log, "\r\n", 2, &written, nullptr);
    FlushFileBuffers(log);
}

namespace {
ULONGLONG startup_clock_ms = 0;
}

void SetStartupClock(ULONGLONG started_ms) { startup_clock_ms = started_ms; }

void StartupTiming(HANDLE log, std::string_view stage, ULONGLONG started_ms,
                   std::string_view details) {
    if (log == nullptr) return;
    const auto now = GetTickCount64();
    PlayerLog(log, "elapsed_ms=" + std::to_string(now - startup_clock_ms) +
        " stage=" + std::string(stage) + " duration_ms=" + std::to_string(now - started_ms) +
        std::string(details));
}

struct PlayerSession::Impl {
    using Object = il2cpp::Object;
    using Method = il2cpp::Method;
    using InitCallback = int (*)(const char*);
    using QuitCallback = void (*)(const Method*);
    using UpdateCallback = void (*)(Object*, const Method*);
    using ReadPreference = Object* (*)(Object*, const Method*);
    using ReadUserInt = std::int32_t (*)(Object*, std::int32_t, const Method*);
    using WriteUserInt = void (*)(Object*, std::int32_t, const Method*);
    using DirectionSelected = void (*)(Object*, bool, std::int32_t, const Method*);
    using BeginDrag = void (*)(Object*, Object*, const Method*);
    using ExitDrag = void (*)(Object*, std::int32_t, const Method*);
    using AssignEnemySkillBlackboard = void (*)(Object*, native::RelicInOut*, const Method*);
    using StormInit = void (*)(Object*, Object*, const Method*);
    static inline Impl* active = nullptr;

    HMODULE game;
    HMODULE engine;
    HANDLE log;
    std::filesystem::path data_directory;
    std::filesystem::path configuration_path;
    std::filesystem::path records_directory;
    DevChannelOptions dev_options;
    il2cpp::Runtime runtime;
    BattleStartup battle{log};
    BattleDiagnostics diagnostics;
    BattleDevChannel dev_channel;
    AssignEnemySkillBlackboard original_assign_enemy_skill_blackboard = nullptr;
    StormInit original_storm_init = nullptr;
    bool storm_init_active = false;
    il2cpp::ScopedRoot driver;
    il2cpp::ScopedRoot local_preference_id;
    il2cpp::Class* preference_wrapper = nullptr;
    InitCallback original_init = nullptr;
    void* init_address = nullptr;
    DWORD unity_thread = 0;
    QuitCallback original_quit = nullptr;
    UpdateCallback original_global_update = nullptr;
    ReadPreference original_read_preference = nullptr;
    ReadUserInt original_read_user_int = nullptr;
    WriteUserInt original_write_user_int = nullptr;
    BeginDrag original_begin_drag = nullptr;
    ExitDrag original_exit_drag = nullptr;
    UpdateCallback original_fixed_update = nullptr;
    const Method* fixed_update_method = nullptr;
    DirectionSelected original_direction_selected = nullptr;
    std::array<KeyboardPreference, 2> keyboard_preferences{{
        {"KEYBOARD_SETTING_V2", L"KEYBOARD_SETTING_V2_h476498874", {}},
        {"KEYBOARD_SETTING", L"KEYBOARD_SETTING_h2904437537", {}},
    }};
    DWORD preference_thread = 0;
    Object* paused_drag_state = nullptr;
    std::uint64_t paused_drag_session = 0;
    bool hooks_initialized = false;
    bool started = false;
    bool runtime_ready = false;
    bool failed = false;
    bool quitting = false;
    bool quit_requested = false;
    bool window_shown = false;
    HWND battle_window = nullptr;
    WNDPROC original_window_proc = nullptr;
    std::optional<std::int32_t> requested_quit_code;
    bool window_close_end_requested = false;
    enum class QuitPhase { EndSession, DisposeEntry, Quit };
    QuitPhase quit_phase = QuitPhase::EndSession;
    std::string window_error;
    std::string last_progress;
    std::string last_record_reported;
    std::uint64_t last_session_reported = 0;
    std::uint64_t last_diag_session = 0;

    Impl(HMODULE module, HMODULE engine_module, HANDLE output, const std::filesystem::path& data,
         const std::filesystem::path& configuration, const std::filesystem::path& records,
         const DevChannelOptions& options)
        : game(module), engine(engine_module), log(output), data_directory(data),
          configuration_path(configuration), records_directory(records), dev_options(options) {
        dev_channel.Configure(dev_options.enable_commands, dev_options.enable_diagnostics,
                              dev_options.tcp_port, dev_options.pause_on_start);
    }

    void LogProgress() {
        if (battle.State() != BattleStartupState::Running) paused_drag_state = nullptr;
        if (battle.SessionNumber() != last_session_reported) {
            PlayerLog(log, "battle_input_loaded session=" + std::to_string(battle.SessionNumber()) +
                " stage=" + battle.Configuration().stage_id + " snapshot_sha256=" + battle.Configuration().snapshot_sha256);
            last_session_reported = battle.SessionNumber();
        }
        if (battle.LastRecordPath() != last_record_reported) {
            last_record_reported = battle.LastRecordPath();
            PlayerLog(log, "session_record=" + last_record_reported);
        }
        const std::string progress = std::to_string(static_cast<int>(battle.State())) + ":" +
                                     std::string(battle.LastStep());
        if (progress != last_progress) {
            PlayerLog(log, "elapsed_ms=" + std::to_string(GetTickCount64() - startup_clock_ms) + " battle_state=" + progress);
            last_progress = progress;
            if (battle.State() == BattleStartupState::Failed) {
                PlayerLog(log, "battle_error=" + std::string(battle.LastError()));
            }
        }
        if (battle.State() == BattleStartupState::Failed && !quit_requested) {
            quit_requested = true;
            RequestQuit(2);
            return;
        }
        static const bool batch_offscreen = []() {
            const wchar_t* cmd = GetCommandLineW();
            return cmd != nullptr && wcsstr(cmd, L"-batchmode") != nullptr;
        }();
        if (!batch_offscreen) {
            if (window_shown && battle.State() == BattleStartupState::EnvironmentReady) {
                ShowWindow(battle_window, SW_HIDE);
                window_shown = false;
            }
            const bool battle_visible =
                battle.State() == BattleStartupState::Ready || battle.State() == BattleStartupState::Running;
            if (!window_shown && battle_window != nullptr && battle_visible) {
                ShowWindow(battle_window, SW_SHOWNOACTIVATE);
                window_shown = true;
            }
            if (!window_shown && battle_window == nullptr &&
                    (battle_visible || battle.State() == BattleStartupState::Finished)) {
                EnumThreadWindows(GetCurrentThreadId(), &ShowBattleWindow,
                                  reinterpret_cast<LPARAM>(this));
                if (!window_error.empty()) throw std::runtime_error(window_error);
            }
        }
    }

    void RequestQuit(std::int32_t code) {
        if (requested_quit_code) return;
        requested_quit_code = code;
        quit_phase = QuitPhase::EndSession;
        PlayerLog(log, "stage=quit_requested exit_code=" + std::to_string(code));
    }

    void EndCurrentBattle() {
        if (battle.FailureConfirmationReady()) {
            battle.ConfirmFailure();
            return;
        }
        battle.End();
    }

    void TickWindowClose() {
        if (!window_close_end_requested) return;
        const auto state = battle.State();
        if (state == BattleStartupState::EnvironmentReady || state == BattleStartupState::Failed) {
            window_close_end_requested = false;
        } else if (state == BattleStartupState::Ready || state == BattleStartupState::Running ||
                   state == BattleStartupState::Finished) {
            EndCurrentBattle();
        }
    }

    void TickQuit() {
        if (quit_phase == QuitPhase::EndSession) {
            battle.Tick();
            const auto state = battle.State();
            if (state == BattleStartupState::Ready || state == BattleStartupState::Running ||
                state == BattleStartupState::Finished) {
                EndCurrentBattle();
                LogProgress();
                return;
            }
            if (state != BattleStartupState::EnvironmentReady && state != BattleStartupState::Failed) {
                LogProgress();
                return;
            }
            battle.Shutdown();
            quit_phase = QuitPhase::DisposeEntry;
            PlayerLog(log, "stage=host_battle_bindings_released_before_quit");
            return;
        }
        if (quit_phase == QuitPhase::DisposeEntry) {
            auto* manager_type = runtime.FindClass("Torappu.Lua", "LuaManager");
            auto* manager = runtime.CallStatic(manager_type, "get_instance");
            runtime.Call(manager, runtime.FindBoundMethod(native::MethodId::DisposeLuaEntry));
            auto* entry = runtime.FindClass("Torappu.Lua", "LuaEntry");
            for (auto name : {"Init", "Update", "Dispose"}) {
                if (runtime.GetStaticField<Object*>(entry, name) != nullptr) {
                    throw std::runtime_error("Original Lua entry callback survived its disposal: " + std::string(name));
                }
            }
            quit_phase = QuitPhase::Quit;
            PlayerLog(log, "stage=original_lua_entry_disposed_before_quit");
            return;
        }
        std::array<void*, 1> arguments{&*requested_quit_code};
        runtime.CallStatic("UnityEngine", "Application", "Quit", arguments,
                           "UnityEngine.CoreModule");
    }

    static LRESULT CALLBACK BattleWindowProc(HWND handle, UINT message, WPARAM wparam, LPARAM lparam) {
        auto* self = active;
        if (self == nullptr || self->original_window_proc == nullptr) {
            return DefWindowProcW(handle, message, wparam, lparam);
        }
        if (message == WM_CLOSE && self->quit_phase != QuitPhase::Quit && !self->quitting) {
            if (!self->configuration_path.empty()) {
                self->RequestQuit(0);
            } else if (!self->requested_quit_code && !self->window_close_end_requested) {
                self->window_close_end_requested = true;
                PlayerLog(self->log, "stage=window_close_end_session_requested");
            }
            return 0;
        }
        const auto result = CallWindowProcW(self->original_window_proc, handle, message, wparam, lparam);
        if (message == WM_NCDESTROY) {
            self->battle_window = nullptr;
            self->original_window_proc = nullptr;
        }
        return result;
    }

    bool PlaceBattleWindow(HWND window) {
        MONITORINFO monitor{sizeof(MONITORINFO)};
        RECT bounds{};
        if (!GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &monitor) ||
            !GetWindowRect(window, &bounds)) {
            window_error = "Cannot read battle window bounds: " + std::to_string(GetLastError());
            return false;
        }
        const auto& work = monitor.rcWork;
        const auto width = (std::min)(bounds.right - bounds.left, work.right - work.left);
        const auto height = (std::min)(bounds.bottom - bounds.top, work.bottom - work.top);
        if (width <= 0 || height <= 0) {
            window_error = "Battle window has invalid dimensions";
            return false;
        }
        if (bounds.left < work.left || bounds.top < work.top ||
            bounds.right > work.right || bounds.bottom > work.bottom) {
            const auto left = work.left + (work.right - work.left - width) / 2;
            const auto top = work.top + (work.bottom - work.top - height) / 2;
            if (!SetWindowPos(window, nullptr, left, top, width, height,
                              SWP_NOACTIVATE | SWP_NOZORDER)) {
                window_error = "Cannot place battle window in work area: " + std::to_string(GetLastError());
                return false;
            }
        }
        PlayerLog(log, "window_dpi=" + std::to_string(GetDpiForWindow(window)));
        return true;
    }

    static BOOL CALLBACK ShowBattleWindow(HWND window, LPARAM parameter) {
        auto* self = reinterpret_cast<Impl*>(parameter);
        DWORD process = 0;
        GetWindowThreadProcessId(window, &process);
        wchar_t name[64];
        if (process == GetCurrentProcessId() && GetClassNameW(window, name, 64) != 0 &&
            lstrcmpW(name, L"UnityWndClass") == 0) {
            if (!self->PlaceBattleWindow(window)) return FALSE;
            SetLastError(0);
            const auto previous = SetWindowLongPtrW(window, GWLP_WNDPROC,
                reinterpret_cast<LONG_PTR>(&BattleWindowProc));
            if (previous == 0) {
                self->window_error = "Cannot bind battle window close: " + std::to_string(GetLastError());
                return FALSE;
            }
            self->battle_window = window;
            self->original_window_proc = reinterpret_cast<WNDPROC>(previous);
            SetWindowTextW(window, L"ArkStudio — 战斗");
            ShowWindow(window, SW_SHOWNOACTIVATE);
            self->window_shown = true;
            PlayerLog(self->log, "stage=battle_window_visible");
        }
        return TRUE;
    }

    void RequireRuntimeReady() const {
        if (GetCurrentThreadId() != unity_thread || !runtime_ready) {
            PlayerLog(log, "startup_error=Player native bindings require completed startup on the Unity thread");
            ExitProcess(2);
        }
    }

    void Begin(Object* bootstrap) {
        RequireRuntimeReady();
        started = true;
        if (dev_options.enable_diagnostics) {
            diagnostics.ActivateOnUnityThread(runtime);
            PlayerLog(log, "stage=diagnostics_activated");
        }

        auto* application = runtime.FindClass("UnityEngine", "Application", "UnityEngine.CoreModule");
        if (runtime.ReadString(runtime.CallStatic(application, "get_productName")) != "ArkStudio") {
            throw std::runtime_error("Unity PlayerPrefs does not have the independent ArkStudio identity");
        }
        for (auto& preference : keyboard_preferences) LoadKeyboardPreference(log, preference);
        preference_wrapper = runtime.FindClass("Torappu", "PlayerPrefsWrapper", "Torappu.Common");
        local_preference_id.Reset(runtime, runtime.NewString("arkstudio-local"));
        preference_thread = GetCurrentThreadId();

        Object* go = runtime.Call(bootstrap, "get_gameObject");
        std::array<void*, 1> name{runtime.NewString("ArkStudioPlayer.BattleSession")};
        runtime.Call(go, "set_name", name);
        driver.Reset(runtime, bootstrap);
        std::array<void*, 1> persistent{go};
        runtime.CallStatic("UnityEngine", "Object", "DontDestroyOnLoad", persistent,
                           "UnityEngine.CoreModule");

        battle.Begin(runtime, util::PathToUtf8(data_directory),
                     configuration_path, records_directory);
        if (!configuration_path.empty()) PlayerLog(log, "battle_input_sha256=" + FileSha256(configuration_path));
        LogProgress();
    }

    void Shutdown() {
        quitting = true;
        if (runtime_ready) {
            battle.Shutdown();
            driver.Reset();
            local_preference_id.Reset();
            PlayerLog(log, "stage=managed_session_released");
        }
    }

    static void OnSplashStart(Object* object, const Method*) {
        auto* self = active;
        if (self == nullptr || self->started || self->failed || self->quitting) return;
        try {
            self->Begin(object);
        } catch (const std::exception& error) {
            self->failed = true;
            PlayerLog(self->log, "startup_error=" + std::string(error.what()));
            std::int32_t code = 2;
            std::array<void*, 1> arguments{&code};
            self->runtime.CallStatic("UnityEngine", "Application", "Quit", arguments,
                                     "UnityEngine.CoreModule");
        }
    }

    static void OnGlobalAwake(Object* object, const Method*) {
        auto* self = active;
        if (self == nullptr) return;
        try {
            self->RequireRuntimeReady();
            auto* type = self->runtime.GetObjectClass(object);
            auto* existing = self->runtime.GetStaticField<Object*>(type, "s_instance");
            if (existing != nullptr && existing != object) {
                auto* transform = self->runtime.Call(object, "get_transform");
                auto* root = self->runtime.Call(transform, "get_root");
                auto* duplicate = self->runtime.Call(root, "get_gameObject");
                std::array<void*, 1> target{duplicate};
                self->runtime.CallStatic("UnityEngine", "Object", "DestroyImmediate", target,
                                         "UnityEngine.CoreModule");
                PlayerLog(self->log, "stage=duplicate_global_instance_removed");
                return;
            }
            self->runtime.SetStaticField(type, "s_instance", object);
            PlayerLog(self->log, "stage=global_instance_registered");
        } catch (const std::exception& error) {
            self->failed = true;
            PlayerLog(self->log, "global_init_error=" + std::string(error.what()));
        }
    }

    static void OnGlobalUpdate(Object* object, const Method* method) {
        auto* self = active;
        if (self == nullptr || self->failed || self->quitting) return;
        if (self->battle.EnvironmentReady()) self->original_global_update(object, method);
    }

    static void OnAssignEnemySkillBlackboard(Object* relic, native::RelicInOut* input, const Method* method) {
        auto* self = active;
        if (input && input->enemy_data &&
            !self->runtime.GetField<Object*>(input->enemy_data, "skills") &&
            !self->runtime.GetStaticField<Object*>(self->runtime.GetObjectClass(relic), "__Hotfix0_DoPreProcess")) {
            return;
        }
        self->original_assign_enemy_skill_blackboard(relic, input, method);
    }

    static void OnStormInit(Object* manager, Object* system, const Method* method) {
        auto* self = active;
        if (self->storm_init_active) {
            self->original_storm_init(manager, system, method);
            return;
        }
        const auto assigned = self->battle.PopulateOpeningWind(system);
        auto* storm = assigned ? self->runtime.GetObjectClass(manager) : nullptr;
        auto* original_fix = storm ? self->runtime.GetStaticField<Object*>(storm, "__Hotfix0_Init") : nullptr;
        self->storm_init_active = true;
        self->original_storm_init(manager, system, method);
        self->storm_init_active = false;
        if (assigned) {
            auto* current_fix = self->runtime.GetStaticField<Object*>(storm, "__Hotfix0_Init");
            const auto& configuration = self->battle.Configuration();
            const auto& wind = configuration.topic_entry.wind_direction;
            PlayerLog(self->log, "storm_opening_input direction=" + wind +
                " actual=" + std::to_string(self->runtime.GetField<std::int32_t>(manager, "m_stormDirection")) +
                " official_hotfix_before=" + (original_fix ? "1" : "0") +
                " official_hotfix_after=" + (current_fix ? "1" : "0") +
                " official_hotfix_preserved=" + (original_fix == current_fix ? "1" : "0"));
        }
    }

    static void OnSplashUpdate(Object* object, const Method*) {
        auto* self = active;
        if (self == nullptr || !self->started || self->failed || self->quitting || !self->driver) return;
        try {
            if (object != self->driver.Get()) return;
            if (self->requested_quit_code) {
                self->TickQuit();
                return;
            }
            self->battle.Tick();
            self->TickWindowClose();
            self->LogProgress();
            if (self->dev_options.enable_diagnostics) {
                const auto cur_session = self->battle.SessionNumber();
                if (cur_session != self->last_diag_session) {
                    self->diagnostics.OnSessionChanged(cur_session);
                    self->last_diag_session = cur_session;
                }
                std::optional<std::uint32_t> cur_frame;
                if (self->battle.ObservedController() != nullptr) {
                    cur_frame = engine::GetBattleCurFrame(self->runtime);
                }
                self->diagnostics.SetCurrentContext(cur_session, cur_frame);
            }
            if (self->dev_channel.Enabled()) {
                std::function<void(Object*)> invoke_fu;
                if (self->original_fixed_update != nullptr) {
                    invoke_fu = [&](Object* ctrl) {
                        const Method* m = self->fixed_update_method;
                        if (m == nullptr && ctrl != nullptr) {
                            m = self->runtime.FindMethod(self->runtime.GetObjectClass(ctrl), "FixedUpdate", 0);
                            self->fixed_update_method = m;
                        }
                        if (m != nullptr) {
                            self->original_fixed_update(ctrl, m);
                        }
                    };
                }
                self->dev_channel.Tick(self->battle, self->runtime, self->diagnostics, self->log, invoke_fu);
                if (self->dev_channel.QuitRequested()) {
                    self->RequestQuit(0);
                    return;
                }
                if (invoke_fu) {
                    self->dev_channel.PumpFastStep(self->battle, self->runtime, invoke_fu);
                }
            }
        } catch (const std::exception& error) {
            PlayerLog(self->log, "battle_tick_error=" + std::string(error.what()));
            if (self->requested_quit_code) {
                self->quitting = true;
                std::int32_t code = 2;
                std::array<void*, 1> arguments{&code};
                self->runtime.CallStatic("UnityEngine", "Application", "Quit", arguments,
                                         "UnityEngine.CoreModule");
            } else {
                self->RequestQuit(2);
            }
        }
    }

    static void OnApplicationQuit(const Method* method) {
        auto* self = active;
        if (self == nullptr) return;
        try {
            self->Shutdown();
        } catch (const std::exception& error) {
            PlayerLog(self->log, "shutdown_error=" + std::string(error.what()));
        }
        self->original_quit(method);
    }

    static Object* OnReadPreference(Object* key, const Method* method) {
        auto* self = active;
        if (key != nullptr && GetCurrentThreadId() == self->preference_thread) {
            const auto name = self->runtime.ReadString(key);
            for (const auto& preference : self->keyboard_preferences) {
                if (name == preference.name) return self->runtime.NewString(preference.value);
            }
        }
        return self->original_read_preference(key, method);
    }

    static std::int32_t OnReadUserInt(Object* key, std::int32_t fallback, const Method* method) {
        auto* self = active;
        if (GetCurrentThreadId() != self->preference_thread || !self->local_preference_id) {
            return self->original_read_user_int(key, fallback, method);
        }
        try {
            std::array<void*, 3> args{self->local_preference_id.Get(), key, &fallback};
            auto* result = self->runtime.CallStatic(self->preference_wrapper, "GetUserInt", args);
            return engine::Unbox<std::int32_t>(self->runtime, result);
        } catch (const std::exception& error) {
            PlayerLog(self->log, "local_preference_read_error=" + std::string(error.what()));
            return fallback;
        }
    }

    static void OnWriteUserInt(Object* key, std::int32_t value, const Method* method) {
        auto* self = active;
        if (GetCurrentThreadId() != self->preference_thread || !self->local_preference_id) {
            self->original_write_user_int(key, value, method);
            return;
        }
        try {
            std::array<void*, 3> args{self->local_preference_id.Get(), key, &value};
            self->runtime.CallStatic(self->preference_wrapper, "SetUserInt", args);
        } catch (const std::exception& error) {
            PlayerLog(self->log, "local_preference_write_error=" + std::string(error.what()));
        }
    }

    Object* CurrentBattleController() {
        auto* type = runtime.FindClass("Torappu.Battle", "BattleController");
        return runtime.GetStaticField<Object*>(type, "s_instance");
    }

    bool ReadBoolean(Object* object, std::string_view method) {
        return engine::Unbox<bool>(runtime, runtime.Call(object, method));
    }

    bool PausedDragActive() const {
        return paused_drag_state != nullptr &&
            paused_drag_session == battle.SessionNumber() &&
            battle.State() == BattleStartupState::Running;
    }

    static void OnBeginDrag(Object* state, Object* card, const Method* method) {
        auto* self = active;
        if (self->battle.State() != BattleStartupState::Running) {
            self->original_begin_drag(state, card, method);
            return;
        }
        auto* controller = self->CurrentBattleController();
        if (controller == nullptr || !self->ReadBoolean(controller, "get_isPaused") ||
            self->ReadBoolean(state, "get_isActiveNode")) {
            self->original_begin_drag(state, card, method);
            return;
        }
        ImmediateDeployment immediate(self->runtime, self->runtime.GetField<Object*>(controller, "m_playerOpQueue"));
        self->original_begin_drag(state, card, method);
        if (!immediate.Blocked() && self->ReadBoolean(state, "get_isActiveNode")) {
            self->paused_drag_state = state;
            self->paused_drag_session = self->battle.SessionNumber();
        }
    }

    static void OnDirectionSelected(Object* state, bool selected, std::int32_t direction, const Method* method) {
        auto* self = active;
        if (selected && self->PausedDragActive() && self->paused_drag_state == state) {
            auto* controller = self->CurrentBattleController();
            ImmediateDeployment immediate(self->runtime, self->runtime.GetField<Object*>(controller, "m_playerOpQueue"));
            const bool blocked = immediate.Blocked();
            self->original_direction_selected(state, !blocked, direction, method);
            return;
        }
        self->original_direction_selected(state, selected, direction, method);
    }

    static void OnExitDrag(Object* state, std::int32_t next_state, const Method* method) {
        auto* self = active;
        self->original_exit_drag(state, next_state, method);
        if (self->paused_drag_state == state) self->paused_drag_state = nullptr;
    }

    static void OnFixedUpdate(Object* controller, const Method* method) {
        auto* self = active;
        self->fixed_update_method = method;
        if (self->PausedDragActive()) return;
        if (self->dev_channel.Enabled() &&
            self->dev_channel.ShouldSuppressFixedUpdate(self->runtime, controller)) {
            return;
        }
        self->original_fixed_update(controller, method);
        if (self->dev_channel.Enabled()) {
            self->dev_channel.OnBattleFixedUpdate(self->runtime, controller);
        }
    }

    template <typename Callback>
    void QueueHook(native::HookId binding, Callback hook, const char* name,
                   Callback* original = nullptr) {
        auto* target = reinterpret_cast<void*>(runtime.BoundHookAddress(binding));
        void* trampoline = nullptr;
        CheckHook(MH_CreateHook(target, std::bit_cast<void*>(hook), original ? &trampoline : nullptr), name);
        if (original != nullptr) *original = std::bit_cast<Callback>(trampoline);
        CheckHook(MH_QueueEnableHook(target), name);
    }

    template <typename Callback>
    void QueueHook(native::HookId binding, Callback hook, Callback& original, const char* name) {
        QueueHook(binding, hook, name, &original);
    }

    void QueueBattleHooks() {
        using native::HookId;
        QueueHook(HookId::GlobalAwake, &OnGlobalAwake, "GlobalInitializer.Awake");
        QueueHook(HookId::GlobalUpdate, &OnGlobalUpdate, original_global_update, "GlobalInitializer.Update");
        QueueHook(HookId::SplashStart, &OnSplashStart, "Splash.Start");
        QueueHook(HookId::SplashUpdate, &OnSplashUpdate, "Splash.Update");
        QueueHook(HookId::ApplicationQuit, &OnApplicationQuit, original_quit, "Application.Quit");
        QueueHook(HookId::ReadPreference, &OnReadPreference, original_read_preference, "PlayerPrefs.GetString");
        QueueHook(HookId::ReadUserInt, &OnReadUserInt, original_read_user_int, "PlayerPrefsWrapper.GetUserInt");
        QueueHook(HookId::WriteUserInt, &OnWriteUserInt, original_write_user_int, "PlayerPrefsWrapper.SetUserInt");
        QueueHook(HookId::BeginDrag, &OnBeginDrag, original_begin_drag, "UIDragAndPutDownState._OnBeginDrag");
        QueueHook(HookId::SelectDirection, &OnDirectionSelected, original_direction_selected, "UIDragAndPutDownState._OnDirectionSelected");
        QueueHook(HookId::ExitDrag, &OnExitDrag, original_exit_drag, "UIDragAndPutDownState.OnExit");
        QueueHook(HookId::BattleFixedUpdate, &OnFixedUpdate, original_fixed_update, "BattleController.FixedUpdate");
        QueueHook(HookId::AssignEnemySkillBlackboard, &OnAssignEnemySkillBlackboard,
                  original_assign_enemy_skill_blackboard, "ESkillBlackboardAssign.DoPreProcess");
        QueueHook(HookId::StormInit, &OnStormInit, original_storm_init, "StormManager.Init");
        if (dev_options.enable_diagnostics) {
            diagnostics.InstallHooks(runtime);
        }
        auto& hook_bus = engine::BattleHookBus::Instance();
        hook_bus.QueueHooks(runtime);
        engine::BattleTracer::Instance().Attach(hook_bus);
        engine::CustomEpSystem::Instance().Attach(hook_bus);
        engine::CustomRuntime::Instance().Attach(hook_bus);
        engine::CustomStageSystem::Instance().Attach(hook_bus);
        engine::custom_map::CustomMapSystem::Instance().Attach(hook_bus);
        engine::ScriptEngine::Instance().Attach(hook_bus);
    }

    static int OnIl2CppInit(const char* domain_name) {
        auto& self = *active;
        const int result = self.original_init(domain_name);
        if (result == 0) return result;
        try {
            if (GetCurrentThreadId() != self.unity_thread) {
                throw std::runtime_error("IL2CPP initialized outside the Unity entry thread");
            }
            self.runtime.AttachCurrentUnityThread();
            InstallStandardCompatibility(self.runtime, self.engine, self.log);
            PlayerLog(self.log, "stage=unity_main_thread_ready");
            self.runtime.ResolveNativeBindings();
            PlayerLog(self.log, "stage=original_native_bindings_verified profile=" + std::string(RuntimeProfileId));
            self.QueueBattleHooks();
            CheckHook(MH_QueueDisableHook(self.init_address), "queue il2cpp_init removal");
            CheckHook(MH_ApplyQueued(), "enable Player hooks");
            CheckHook(MH_RemoveHook(self.init_address), "remove il2cpp_init hook");
            self.runtime_ready = true;
            PlayerLog(self.log, "stage=battle_entry_installed");
        } catch (const std::exception& error) {
            PlayerLog(self.log, "startup_error=IL2CPP bootstrap: " + std::string(error.what()));
            ExitProcess(2);
        }
        return result;
    }

    void Install() {
        if (active != nullptr) throw std::runtime_error("A Player session is already installed");
        wchar_t path[32768];
        const DWORD length = GetModuleFileNameW(game, path, 32768);
        if (length == 0 || length == 32768 || CachedPeImageSha256(path) != RuntimeBinaryPeSha256) {
            throw std::runtime_error("Unsupported GameAssembly identity; native hooks not installed");
        }
        runtime.Bind(game);
        init_address = std::bit_cast<void*>(GetProcAddress(game, "il2cpp_init"));
        if (!il2cpp::IsExecutableImageAddress(game, init_address)) {
            throw std::runtime_error("GameAssembly il2cpp_init export is missing or not executable");
        }
        CheckHook(MH_Initialize(), "MH_Initialize");
        hooks_initialized = true;
        void* trampoline = nullptr;
        CheckHook(MH_CreateHook(init_address, std::bit_cast<void*>(&OnIl2CppInit), &trampoline),
                  "install il2cpp_init hook");
        original_init = std::bit_cast<InitCallback>(trampoline);
        unity_thread = GetCurrentThreadId();
        active = this;
        CheckHook(MH_EnableHook(init_address), "enable il2cpp_init hook");
        PlayerLog(log, "stage=il2cpp_init_hook_installed");
    }

    ~Impl() {
        // UnityMain 已返回，不再访问已关闭 domain；正常释放在 ApplicationQuit 内完成。
        driver.Detach();
        local_preference_id.Detach();
        if (battle_window != nullptr && original_window_proc != nullptr && IsWindow(battle_window)) {
            SetWindowLongPtrW(battle_window, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(original_window_proc));
        }
        if (hooks_initialized) MH_Uninitialize();
        if (active == this) active = nullptr;
    }
};

PlayerSession::PlayerSession(HMODULE game, HMODULE engine, HANDLE log,
                             const std::filesystem::path& data_directory,
                             const std::filesystem::path& configuration_path,
                             const std::filesystem::path& records_directory,
                             const DevChannelOptions& dev_options)
    : impl_(std::make_unique<Impl>(game, engine, log, data_directory, configuration_path, records_directory, dev_options)) {}
PlayerSession::~PlayerSession() = default;
void PlayerSession::Install() { impl_->Install(); }

}  // namespace ark
