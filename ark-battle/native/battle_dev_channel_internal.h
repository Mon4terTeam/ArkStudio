#pragma once

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>

#include "battle_dev_channel.h"

#include "battle.h"
#include "battle_diagnostics.h"
#include "il2cpp.h"

#include <nlohmann/json.hpp>

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <string_view>

namespace ark {

namespace dev_detail {

inline constexpr std::size_t kMaxTcpRequestBytes = 4u * 1024u * 1024u;
inline constexpr std::size_t kMaxTcpResponseBytes = 1048576u;
inline constexpr std::size_t kMaxDiagnosticsPageBytes = 131072u;
inline constexpr ULONGLONG kPausedIdleThrottleDelayMs = 1000;
inline constexpr std::uint32_t kAutoPauseTargetFrame = 2;
inline constexpr std::int32_t kIdleTargetFrameRate = 5;
inline constexpr long kIdleSelectSliceUs = 50000;
inline constexpr ULONGLONG kIdleSleepBudgetPausedMs = 6000;
inline constexpr ULONGLONG kIdleSleepBudgetEnvReadyMs = 6000;
inline constexpr long kHeadlessCoalesceSelectUs = 4000;
inline constexpr ULONGLONG kHeadlessBurstMaxMs = 200;
inline constexpr std::uint32_t kHeadlessFramesPerYield = 240;
inline constexpr ULONGLONG kHeadlessSyncStepBudgetMs = 2000;
inline constexpr std::uint32_t kHeadlessSyncStepMaxBatch = 4096;
inline constexpr ULONGLONG kHeadlessAsyncStepBudgetMs = 250;
inline constexpr std::uint32_t kHeadlessAsyncStepMaxBatch = 2048;
inline constexpr float kDefaultUnityMaxDeltaTime = 0.33333334f;

inline nlohmann::json JsonFloat(float value) {
    if (!std::isfinite(value)) return nullptr;
    return static_cast<double>(value);
}

std::int32_t PlayerSideDefault(il2cpp::Runtime& runtime);
std::int32_t PlayerSideForController(il2cpp::Runtime& runtime, il2cpp::Object* controller);
void SetControllerPaused(il2cpp::Runtime& runtime, il2cpp::Object* controller, bool paused);
bool ControllerPlaying(il2cpp::Runtime& runtime, il2cpp::Object* controller);
bool ControllerPaused(il2cpp::Runtime& runtime, il2cpp::Object* controller);
std::int32_t PendingOpsCount(il2cpp::Runtime& runtime, il2cpp::Object* controller);
void SetUnityTimeScale(il2cpp::Runtime& runtime, float scale);
float GetUnityTimeScale(il2cpp::Runtime& runtime);
std::int32_t GetUnityRenderedFrameCount(il2cpp::Runtime& runtime);
void SetUnityMaxDeltaTime(il2cpp::Runtime& runtime, float max_dt);
float GetUnityFixedDeltaTime(il2cpp::Runtime& runtime);
void SetUnityCaptureDeltaTime(il2cpp::Runtime& runtime, float dt);
void TickFixedDotweens(il2cpp::Runtime& runtime);
bool IsHeadlessBatchMode() noexcept;

nlohmann::json MakeBaseReply(bool ok, std::string_view cmd);
std::string OkReply(std::string_view cmd, nlohmann::json body = nlohmann::json::object());
std::string ErrReply(std::string_view cmd, std::string_view error, std::string_view message);

}  // namespace dev_detail

struct BattleDevChannel::Impl {
    bool commands_enabled = false;
    bool diagnostics_enabled = false;
    std::uint16_t tcp_port = 0;
    bool pause_on_start = false;
    bool quit_requested = false;
    std::uint64_t auto_paused_session = 0;

    bool announced = false;
    bool wsa_initialized = false;
    SOCKET listen_socket = INVALID_SOCKET;
    SOCKET client_socket = INVALID_SOCKET;
    std::string tcp_recv_buf;

    bool step_active = false;
    bool step_fast_mode = false;
    bool step_suppress_burst = false;
    bool step_pending_pause = false;
    bool in_fast_pump = false;
    std::uint64_t step_session = 0;
    std::optional<std::uint32_t> step_target_frame;

    ULONGLONG last_command_ms = 0;
    BattleStartupState last_observed_state = BattleStartupState::Idle;
    std::uint64_t uncapped_session = 0;
    bool startup_uncapped = false;
    bool idle_throttled = false;
    bool yield_frame_after_execute = false;
    bool render_flush_active = false;
    std::int32_t render_flush_target = 0;
    ULONGLONG headless_burst_start_ms = 0;
    std::uint32_t headless_frames_since_yield = 0;
    const std::function<void(il2cpp::Object*)>* active_fixed_update = nullptr;

    ~Impl();

    bool Enabled() const noexcept { return commands_enabled || diagnostics_enabled || tcp_port != 0; }

    // Implemented in battle_dev_channel.cpp
    void ApplyTargetFrameRate(il2cpp::Runtime& runtime, std::int32_t rate, bool disable_vsync);
    void SetIdleThrottled(il2cpp::Runtime& runtime, bool throttle);
    void NoteActivity(il2cpp::Runtime& runtime);
    void ClearStep() noexcept;
    void DisconnectTcpClient() noexcept;
    void EnsureTcpListener(HANDLE log);
    bool SendAllTcp(SOCKET sock, const std::string& data);
    void TickTcp(BattleStartup& battle, il2cpp::Runtime& runtime,
                 const BattleDiagnostics& diagnostics, HANDLE log);
    void Tick(BattleStartup& battle, il2cpp::Runtime& runtime,
              const BattleDiagnostics& diagnostics, HANDLE log,
              const std::function<void(il2cpp::Object*)>& invoke_fixed_update);
    void PumpFastStep(BattleStartup& battle, il2cpp::Runtime& runtime,
                      const std::function<void(il2cpp::Object*)>& invoke_fixed_update);
    void PumpFastStepBudget(BattleStartup& battle, il2cpp::Runtime& runtime,
                            const std::function<void(il2cpp::Object*)>& invoke_fixed_update,
                            ULONGLONG budget_ms, std::uint32_t max_batch);
    bool ShouldSuppressFixedUpdate(il2cpp::Runtime& runtime, il2cpp::Object* controller) const noexcept;
    void OnBattleFixedUpdate(il2cpp::Runtime& runtime, il2cpp::Object* controller);

    // Implemented in battle_dev_commands.cpp
    il2cpp::Object* RequirePlayingController(BattleStartup& battle, il2cpp::Runtime& runtime) const;
    il2cpp::Object* FindDeckCard(il2cpp::Runtime& runtime, il2cpp::Object* controller,
                                 std::optional<std::uint32_t> card_uid,
                                 const std::optional<std::string>& char_id) const;
    il2cpp::Object* FindAliveCharacter(il2cpp::Runtime& runtime, il2cpp::Object* controller,
                                       std::optional<std::uint32_t> unit_uid,
                                       const std::optional<std::string>& char_id) const;
    nlohmann::json BuildStateJson(BattleStartup& battle, il2cpp::Runtime& runtime,
                                  const BattleDiagnostics& diagnostics) const;
    std::string HandleState(BattleStartup& battle, il2cpp::Runtime& runtime,
                            const BattleDiagnostics& diagnostics) const;
    std::string HandleMap(BattleStartup& battle, il2cpp::Runtime& runtime) const;
    std::string HandleDiagnostics(const BattleDiagnostics& diagnostics, std::uint64_t after) const;
    std::string HandlePause(BattleStartup& battle, il2cpp::Runtime& runtime, bool paused);
    std::string HandleSpeed(BattleStartup& battle, il2cpp::Runtime& runtime, std::string_view level);
    std::string HandleStep(BattleStartup& battle, il2cpp::Runtime& runtime,
                           const BattleDiagnostics& diagnostics,
                           std::optional<std::int64_t> frames,
                           std::optional<std::int64_t> to_frame,
                           const std::optional<std::string>& mode_opt,
                           bool sync_step);
    std::string HandleTimeScale(BattleStartup& battle, il2cpp::Runtime& runtime, double scale);
    std::string HandleLuaEval(BattleStartup& battle, il2cpp::Runtime& runtime,
                              const std::string& code, bool raw_json);
    std::string HandleDeploy(BattleStartup& battle, il2cpp::Runtime& runtime,
                             std::optional<std::uint32_t> card_uid,
                             const std::optional<std::string>& char_id,
                             std::int32_t row, std::int32_t col,
                             std::string_view direction_str);
    std::string HandleSkill(BattleStartup& battle, il2cpp::Runtime& runtime,
                            std::optional<std::uint32_t> unit_uid,
                            const std::optional<std::string>& char_id,
                            const std::string& extra);
    std::string HandleWithdraw(BattleStartup& battle, il2cpp::Runtime& runtime,
                               std::optional<std::uint32_t> unit_uid,
                               const std::optional<std::string>& char_id);
    std::string Execute(std::string_view raw, BattleStartup& battle, il2cpp::Runtime& runtime,
                        const BattleDiagnostics& diagnostics);
};

}  // namespace ark
