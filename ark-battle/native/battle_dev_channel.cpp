#include "battle_dev_channel_internal.h"

#include "bootstrap.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "protocol.h"

#include <algorithm>
#include <array>
#include <stdexcept>

namespace ark {

namespace dev_detail {

namespace {

std::int32_t PauseKeyUiController(il2cpp::Runtime& runtime) {
    auto* key_type = runtime.FindClass("Torappu.Battle", "Consts+BattlePauseKey");
    return runtime.GetStaticField<std::int32_t>(key_type, "UI_CONTROLLER");
}

bool HasInteractiveWindowMessage() noexcept {
    MSG msg{};
    return PeekMessageW(&msg, nullptr, WM_CLOSE, WM_CLOSE, PM_NOREMOVE) ||
           PeekMessageW(&msg, nullptr, WM_QUIT, WM_QUIT, PM_NOREMOVE) ||
           PeekMessageW(&msg, nullptr, WM_KEYDOWN, WM_KEYUP, PM_NOREMOVE) ||
           PeekMessageW(&msg, nullptr, WM_LBUTTONDOWN, WM_RBUTTONUP, PM_NOREMOVE);
}

}  // namespace

std::int32_t PlayerSideDefault(il2cpp::Runtime& runtime) {
    auto* side_type = runtime.FindClass("Torappu", "PlayerSide", "Torappu.Common");
    return runtime.GetStaticField<std::int32_t>(side_type, "DEFAULT");
}

std::int32_t PlayerSideForController(il2cpp::Runtime& runtime, il2cpp::Object* controller) {
    if (controller != nullptr) {
        if (const auto* getter = runtime.TryFindMethod(controller, "get_playerSide", 0)) {
            if (auto* boxed = runtime.Call(controller, getter)) {
                return engine::Unbox<std::int32_t>(runtime, boxed);
            }
        }
    }
    return PlayerSideDefault(runtime);
}

void SetControllerPaused(il2cpp::Runtime& runtime, il2cpp::Object* controller, bool paused) {
    auto key = PauseKeyUiController(runtime);
    std::array<void*, 2> args{&paused, &key};
    runtime.Call(controller, "SetPaused", args);
}

bool ControllerPlaying(il2cpp::Runtime& runtime, il2cpp::Object* controller) {
    return controller != nullptr &&
           engine::Unbox<bool>(runtime, runtime.Call(controller, "get_isPlaying"));
}

bool ControllerPaused(il2cpp::Runtime& runtime, il2cpp::Object* controller) {
    return controller != nullptr &&
           engine::Unbox<bool>(runtime, runtime.Call(controller, "get_isPaused"));
}

std::int32_t PendingOpsCount(il2cpp::Runtime& runtime, il2cpp::Object* controller) {
    if (controller == nullptr) return 0;
    auto* op_queue = runtime.GetField<il2cpp::Object*>(controller, "m_playerOpQueue");
    if (op_queue == nullptr) return 0;
    auto* queue = runtime.GetField<il2cpp::Object*>(op_queue, "m_queue");
    if (queue == nullptr) return 0;
    return engine::Unbox<std::int32_t>(runtime, runtime.Call(queue, "get_Count"));
}

void SetUnityTimeScale(il2cpp::Runtime& runtime, float scale) {
    std::array<void*, 1> args{&scale};
    runtime.CallStatic("UnityEngine", "Time", "set_timeScale", args, "UnityEngine.CoreModule");
}

float GetUnityTimeScale(il2cpp::Runtime& runtime) {
    return engine::Unbox<float>(
        runtime,
        runtime.CallStatic("UnityEngine", "Time", "get_timeScale", {}, "UnityEngine.CoreModule"));
}

std::int32_t GetUnityRenderedFrameCount(il2cpp::Runtime& runtime) {
    const auto* m = runtime.FindBoundMethod(native::MethodId::TimeGetRenderedFrameCount);
    return engine::UnboxOr<std::int32_t>(runtime, runtime.Call(nullptr, m), 0);
}

void SetUnityMaxDeltaTime(il2cpp::Runtime& runtime, float max_dt) {
    std::array<void*, 1> args{&max_dt};
    runtime.CallStatic("UnityEngine", "Time", "set_maximumDeltaTime", args, "UnityEngine.CoreModule");
}

float GetUnityFixedDeltaTime(il2cpp::Runtime& runtime) {
    const auto* m = runtime.FindBoundMethod(native::MethodId::TimeGetFixedDeltaTime);
    const float v = engine::UnboxOr<float>(runtime, runtime.Call(nullptr, m), 1.0f / 30.0f);
    return (v > 0.0f && std::isfinite(v)) ? v : (1.0f / 30.0f);
}

void SetUnityCaptureDeltaTime(il2cpp::Runtime& runtime, float dt) {
    std::array<void*, 1> args{&dt};
    runtime.Call(nullptr, runtime.FindBoundMethod(native::MethodId::TimeSetCaptureDeltaTime), args);
}

void TickFixedDotweens(il2cpp::Runtime& runtime) {
    auto* tm_cls = runtime.TryFindClass("DG.Tweening.Core", "TweenManager", "DOTween");
    if (!tm_cls || !runtime.HasField(tm_cls, "hasActiveFixedTweens")) return;
    if (!runtime.GetStaticField<bool>(tm_cls, "hasActiveFixedTweens")) return;
    float fdt = GetUnityFixedDeltaTime(runtime);
    std::int32_t update_type = 2;  // DG.Tweening.UpdateType.Fixed
    std::array<void*, 3> args{&update_type, &fdt, &fdt};
    runtime.Call(nullptr, runtime.FindBoundMethod(native::MethodId::TweenManagerUpdate), args);
}

bool IsHeadlessBatchMode() noexcept {
    static const bool cached = []() {
        const wchar_t* cmd = GetCommandLineW();
        return cmd != nullptr &&
               (wcsstr(cmd, L"-batchmode") != nullptr || wcsstr(cmd, L"-nographics") != nullptr);
    }();
    return cached;
}

nlohmann::json MakeBaseReply(bool ok, std::string_view cmd) {
    return nlohmann::json{
        {"schema", PlayerDevChannelSchema},
        {"ok", ok},
        {"cmd", cmd},
        {"pid", GetCurrentProcessId()},
    };
}

std::string OkReply(std::string_view cmd, nlohmann::json body) {
    if (!body.is_object()) body = nlohmann::json::object();
    body["schema"] = PlayerDevChannelSchema;
    body["ok"] = true;
    body["cmd"] = cmd;
    body["pid"] = GetCurrentProcessId();
    return body.dump() + "\n";
}

std::string ErrReply(std::string_view cmd, std::string_view error, std::string_view message) {
    nlohmann::json j = MakeBaseReply(false, cmd);
    j["error"] = error;
    j["message"] = message;
    return j.dump() + "\n";
}

}  // namespace dev_detail

using namespace dev_detail;

BattleDevChannel::Impl::~Impl() {
    if (client_socket != INVALID_SOCKET) closesocket(client_socket);
    if (listen_socket != INVALID_SOCKET) closesocket(listen_socket);
    if (wsa_initialized) WSACleanup();
}

void BattleDevChannel::Impl::ApplyTargetFrameRate(il2cpp::Runtime& runtime, std::int32_t rate,
                                                  bool disable_vsync) {
    if (disable_vsync) {
        if (auto* qs = runtime.TryFindClass("UnityEngine", "QualitySettings", "UnityEngine.CoreModule")) {
            if (const auto* m = runtime.TryFindMethod(qs, "set_vSyncCount", 1, true)) {
                std::int32_t vsync = 0;
                std::array<void*, 1> vargs{&vsync};
                runtime.Call(nullptr, m, vargs);
            }
        }
    }
    if (auto* app = runtime.TryFindClass("UnityEngine", "Application", "UnityEngine.CoreModule")) {
        if (const auto* m = runtime.TryFindMethod(app, "set_targetFrameRate", 1, true)) {
            std::array<void*, 1> args{&rate};
            runtime.Call(nullptr, m, args);
        }
    }
}

void BattleDevChannel::Impl::SetIdleThrottled(il2cpp::Runtime& runtime, bool throttle) {
    if (idle_throttled == throttle) return;
    idle_throttled = throttle;
    ApplyTargetFrameRate(runtime, throttle ? kIdleTargetFrameRate : -1,
                         throttle || IsHeadlessBatchMode());
}

void BattleDevChannel::Impl::NoteActivity(il2cpp::Runtime& runtime) {
    last_command_ms = GetTickCount64();
    if (idle_throttled) {
        SetIdleThrottled(runtime, false);
    }
}

void BattleDevChannel::Impl::ClearStep() noexcept {
    step_active = false;
    step_fast_mode = false;
    step_pending_pause = false;
    in_fast_pump = false;
    step_session = 0;
    step_target_frame.reset();
}

void BattleDevChannel::Impl::DisconnectTcpClient() noexcept {
    if (client_socket != INVALID_SOCKET) {
        closesocket(client_socket);
        client_socket = INVALID_SOCKET;
    }
    tcp_recv_buf.clear();
}

void BattleDevChannel::Impl::EnsureTcpListener(HANDLE log) {
    if (listen_socket != INVALID_SOCKET) return;
    WSADATA wsa{};
    if (!wsa_initialized) {
        if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
            throw std::runtime_error("WSAStartup failed: " + std::to_string(WSAGetLastError()));
        }
        wsa_initialized = true;
    }
    listen_socket = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (listen_socket == INVALID_SOCKET) {
        throw std::runtime_error("socket() failed: " + std::to_string(WSAGetLastError()));
    }
    BOOL reuse = TRUE;
    setsockopt(listen_socket, SOL_SOCKET, SO_REUSEADDR,
               reinterpret_cast<const char*>(&reuse), sizeof(reuse));
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(tcp_port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(listen_socket, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) == SOCKET_ERROR) {
        const int err = WSAGetLastError();
        closesocket(listen_socket);
        listen_socket = INVALID_SOCKET;
        throw std::runtime_error("bind(127.0.0.1:" + std::to_string(tcp_port) + ") failed: " +
                                 std::to_string(err));
    }
    if (listen(listen_socket, 4) == SOCKET_ERROR) {
        const int err = WSAGetLastError();
        closesocket(listen_socket);
        listen_socket = INVALID_SOCKET;
        throw std::runtime_error("listen() failed: " + std::to_string(err));
    }
    u_long non_blocking = 1;
    ioctlsocket(listen_socket, FIONBIO, &non_blocking);
    if (!announced) {
        PlayerLog(log, "dev_channel=tcp port=" + std::to_string(tcp_port) +
            " pid=" + std::to_string(GetCurrentProcessId()) +
            " commands=" + (commands_enabled ? "1" : "0") +
            " diagnostics=" + (diagnostics_enabled ? "1" : "0") +
            " pause_on_start=" + (pause_on_start ? "1" : "0"));
        announced = true;
    }
}

bool BattleDevChannel::Impl::SendAllTcp(SOCKET sock, const std::string& data) {
    std::size_t sent_total = 0;
    const ULONGLONG deadline = GetTickCount64() + 5000;
    while (sent_total < data.size()) {
        const int chunk = static_cast<int>(std::min<std::size_t>(data.size() - sent_total, 65536));
        const int n = send(sock, data.data() + sent_total, chunk, 0);
        if (n > 0) {
            sent_total += static_cast<std::size_t>(n);
            continue;
        }
        const int err = WSAGetLastError();
        if (err == WSAEWOULDBLOCK) {
            if (GetTickCount64() > deadline) return false;
            Sleep(1);
            continue;
        }
        return false;
    }
    return true;
}

void BattleDevChannel::Impl::TickTcp(BattleStartup& battle, il2cpp::Runtime& runtime,
                                     const BattleDiagnostics& diagnostics, HANDLE log) {
    EnsureTcpListener(log);
    // When idle-throttled (>1s since last command in paused Running or EnvironmentReady),
    // park in kernel select() so software-rendered Lavapipe drops from ~930% CPU to <25%
    // while any incoming TCP command wakes select() in <1ms and executes on this exact tick.
    if (idle_throttled && tcp_recv_buf.find('\n') == std::string::npos) {
        const ULONGLONG budget_ms = (battle.State() == BattleStartupState::EnvironmentReady)
            ? kIdleSleepBudgetEnvReadyMs
            : kIdleSleepBudgetPausedMs;
        const ULONGLONG deadline = GetTickCount64() + budget_ms;
        bool woke_for_io = false;
        while (GetTickCount64() < deadline) {
            SOCKET watch_sock = (client_socket != INVALID_SOCKET) ? client_socket : listen_socket;
            fd_set readfds;
            FD_ZERO(&readfds);
            FD_SET(watch_sock, &readfds);
            timeval tv{};
            tv.tv_sec = 0;
            tv.tv_usec = kIdleSelectSliceUs;
            const int ready = select(0, &readfds, nullptr, nullptr, &tv);
            if (ready > 0 || ready == SOCKET_ERROR) {
                woke_for_io = true;
                break;
            }
            if (HasInteractiveWindowMessage()) {
                break;
            }
        }
        if (!woke_for_io) {
            return;
        }
    }

    const bool headless = IsHeadlessBatchMode();
    const int max_iters = headless ? 512 : 16;
    headless_burst_start_ms = GetTickCount64();
    headless_frames_since_yield = 0;

    for (int iter = 0; iter < max_iters; ++iter) {
        if (client_socket == INVALID_SOCKET) {
            SOCKET accepted = accept(listen_socket, nullptr, nullptr);
            if (accepted == INVALID_SOCKET) return;
            u_long non_blocking = 1;
            ioctlsocket(accepted, FIONBIO, &non_blocking);
            BOOL nodelay = TRUE;
            setsockopt(accepted, IPPROTO_TCP, TCP_NODELAY,
                       reinterpret_cast<const char*>(&nodelay), sizeof(nodelay));
            client_socket = accepted;
            tcp_recv_buf.clear();
            NoteActivity(runtime);
        }
        char buf[8192];
        for (;;) {
            const int n = recv(client_socket, buf, sizeof(buf), 0);
            if (n > 0) {
                NoteActivity(runtime);
                tcp_recv_buf.append(buf, static_cast<std::size_t>(n));
                if (tcp_recv_buf.size() > kMaxTcpRequestBytes) {
                    SendAllTcp(client_socket,
                               ErrReply("", "request_too_large", "TCP request exceeded 4 MiB"));
                    DisconnectTcpClient();
                    return;
                }
                continue;
            }
            if (n == 0) {
                if (tcp_recv_buf.find('\n') == std::string::npos) {
                    DisconnectTcpClient();
                    return;
                }
                break;
            }
            const int err = WSAGetLastError();
            if (err == WSAEWOULDBLOCK) break;
            DisconnectTcpClient();
            return;
        }
        const auto nl = tcp_recv_buf.find('\n');
        if (nl == std::string::npos) return;
        std::string line = tcp_recv_buf.substr(0, nl + 1);
        tcp_recv_buf.erase(0, nl + 1);
        auto reply = Execute(line, battle, runtime, diagnostics);
        if (reply.size() > kMaxTcpResponseBytes) {
            reply = ErrReply("", "response_too_large", "Response exceeded 1 MiB buffer");
        }
        if (!SendAllTcp(client_socket, reply)) {
            DisconnectTcpClient();
            return;
        }
        if (quit_requested || yield_frame_after_execute) return;

        // In headless -batchmode while battle is paused and idle-ready, wait up to 4ms for
        // back-to-back client RPCs so sequential RPC bursts avoid 15ms Unity headless frames.
        if (headless &&
            tcp_recv_buf.find('\n') == std::string::npos &&
            client_socket != INVALID_SOCKET &&
            !step_active &&
            !render_flush_active &&
            !idle_throttled &&
            battle.State() == BattleStartupState::Running) {
            auto* controller = battle.ObservedController();
            if (ControllerPlaying(runtime, controller) && ControllerPaused(runtime, controller)) {
                const ULONGLONG elapsed_ms = GetTickCount64() - headless_burst_start_ms;
                if (elapsed_ms >= kHeadlessBurstMaxMs ||
                    headless_frames_since_yield >= kHeadlessFramesPerYield) {
                    return;
                }
                fd_set readfds;
                FD_ZERO(&readfds);
                FD_SET(client_socket, &readfds);
                timeval tv{};
                tv.tv_sec = 0;
                tv.tv_usec = kHeadlessCoalesceSelectUs;
                const int ready = select(0, &readfds, nullptr, nullptr, &tv);
                if (ready <= 0) return;
            }
        }
    }
}

void BattleDevChannel::Impl::Tick(BattleStartup& battle, il2cpp::Runtime& runtime,
                                  const BattleDiagnostics& diagnostics, HANDLE log,
                                  const std::function<void(il2cpp::Object*)>& invoke_fixed_update) {
    if (!Enabled()) return;
    struct ScopedFixedUpdate final {
        const std::function<void(il2cpp::Object*)>*& slot;
        explicit ScopedFixedUpdate(const std::function<void(il2cpp::Object*)>*& s,
                                   const std::function<void(il2cpp::Object*)>* cb) noexcept
            : slot(s) { slot = cb; }
        ~ScopedFixedUpdate() noexcept { slot = nullptr; }
    } scoped_fu(active_fixed_update, invoke_fixed_update ? &invoke_fixed_update : nullptr);

    const ULONGLONG now_ms = GetTickCount64();
    if (last_command_ms == 0) {
        last_command_ms = now_ms;
    }
    const auto cur_state = battle.State();
    if (cur_state != last_observed_state) {
        if (cur_state == BattleStartupState::EnvironmentReady) {
            if (now_ms - last_command_ms < kPausedIdleThrottleDelayMs) {
                idle_throttled = false;
                ApplyTargetFrameRate(runtime, -1, false);
            }
        } else if (cur_state != BattleStartupState::Finished) {
            NoteActivity(runtime);
        }
        last_observed_state = cur_state;
    }

    if (IsHeadlessBatchMode() && !idle_throttled) {
        if (!startup_uncapped) {
            ApplyTargetFrameRate(runtime, -1, true);
            startup_uncapped = true;
        }
        if (cur_state == BattleStartupState::Running) {
            auto* controller = battle.ObservedController();
            if (ControllerPlaying(runtime, controller) && uncapped_session != battle.SessionNumber()) {
                ApplyTargetFrameRate(runtime, -1, true);
                uncapped_session = battle.SessionNumber();
            }
        }
    }

    if (pause_on_start && cur_state == BattleStartupState::Running) {
        auto* controller = battle.ObservedController();
        if (ControllerPlaying(runtime, controller) && auto_paused_session != battle.SessionNumber()) {
            const auto cur_frame = engine::GetBattleCurFrame(runtime);
            if (cur_frame >= kAutoPauseTargetFrame) {
                SetControllerPaused(runtime, controller, true);
                auto_paused_session = battle.SessionNumber();
                NoteActivity(runtime);
                PlayerLog(log, "dev_channel_auto_paused session=" + std::to_string(auto_paused_session) +
                    " frame=" + std::to_string(cur_frame));
            } else if (commands_enabled) {
                auto_paused_session = battle.SessionNumber();
                step_active = true;
                step_fast_mode = true;
                step_session = battle.SessionNumber();
                step_target_frame = kAutoPauseTargetFrame;
                NoteActivity(runtime);
                PlayerLog(log, "dev_channel_auto_pause_pump session=" + std::to_string(auto_paused_session) +
                    " from_frame=" + std::to_string(cur_frame) +
                    " to_frame=" + std::to_string(kAutoPauseTargetFrame));
            }
        }
    }

    step_suppress_burst = false;
    if (step_pending_pause) {
        step_pending_pause = false;
        auto* controller = battle.ObservedController();
        if (cur_state == BattleStartupState::Running && ControllerPlaying(runtime, controller)) {
            SetControllerPaused(runtime, controller, true);
        }
        ClearStep();
    }
    if (step_active) {
        auto* controller = battle.ObservedController();
        if (cur_state != BattleStartupState::Running ||
            battle.SessionNumber() != step_session ||
            !ControllerPlaying(runtime, controller)) {
            ClearStep();
        }
    }

    if (render_flush_active) {
        const auto cur_rf = GetUnityRenderedFrameCount(runtime);
        if (cur_rf >= render_flush_target) {
            render_flush_active = false;
        }
    }

    bool can_idle_throttle = false;
    if (!step_active && !render_flush_active && !quit_requested) {
        if (cur_state == BattleStartupState::Running) {
            auto* controller = battle.ObservedController();
            can_idle_throttle = ControllerPlaying(runtime, controller) &&
                                ControllerPaused(runtime, controller);
        } else if (cur_state == BattleStartupState::EnvironmentReady) {
            can_idle_throttle = true;
        }
    }
    if (!can_idle_throttle) {
        SetIdleThrottled(runtime, false);
    } else if (GetTickCount64() - last_command_ms >= kPausedIdleThrottleDelayMs) {
        SetIdleThrottled(runtime, true);
    }

    if (tcp_port != 0) {
        TickTcp(battle, runtime, diagnostics, log);
    }
}

void BattleDevChannel::Impl::PumpFastStep(BattleStartup& battle, il2cpp::Runtime& runtime,
                                          const std::function<void(il2cpp::Object*)>& invoke_fixed_update) {
    const ULONGLONG budget_ms = IsHeadlessBatchMode() ? kHeadlessAsyncStepBudgetMs : 25;
    const std::uint32_t max_batch = IsHeadlessBatchMode() ? kHeadlessAsyncStepMaxBatch : 256;
    PumpFastStepBudget(battle, runtime, invoke_fixed_update, budget_ms, max_batch);
}

void BattleDevChannel::Impl::PumpFastStepBudget(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                const std::function<void(il2cpp::Object*)>& invoke_fixed_update,
                                                ULONGLONG budget_ms, std::uint32_t max_batch) {
    if (!Enabled() || !commands_enabled || !step_active || !step_fast_mode || !step_target_frame) return;
    auto* controller = battle.ObservedController();
    if (battle.State() != BattleStartupState::Running ||
        battle.SessionNumber() != step_session ||
        !ControllerPlaying(runtime, controller)) {
        ClearStep();
        return;
    }
    auto* bc_cls = runtime.FindClass("Torappu.Battle", "BattleController");
    const auto* get_frame_m = runtime.FindMethod(bc_cls, "get_fixedFrameCnt", 0, true);
    const auto* get_playing_m = runtime.FindMethod(runtime.GetObjectClass(controller), "get_isPlaying", 0, false);
    auto current_frame = engine::Unbox<std::uint32_t>(runtime, runtime.Call(nullptr, get_frame_m));
    if (current_frame >= *step_target_frame) {
        SetControllerPaused(runtime, controller, true);
        ClearStep();
        return;
    }

    // Best-effort direct FixedUpdate pump: keep isPaused=false and Time.timeScale=1.0 during each tick,
    // then re-pause BEFORE returning to Unity so Unity's TimeManager emits zero stray ticks.
    SetControllerPaused(runtime, controller, false);
    in_fast_pump = true;
    struct FastPumpGuard final {
        Impl& self;
        il2cpp::Runtime& rt;
        il2cpp::Object* ctrl;
        bool completed = false;
        ~FastPumpGuard() noexcept {
            self.in_fast_pump = false;
            if (!completed) {
                self.ClearStep();
                try {
                    SetControllerPaused(rt, ctrl, true);
                } catch (...) {}
            }
        }
    } guard{*this, runtime, controller};

    const ULONGLONG budget_deadline = GetTickCount64() + budget_ms;
    std::uint32_t batch = 0;
    bool still_playing = true;
    while (current_frame < *step_target_frame && batch < max_batch) {
        invoke_fixed_update(controller);
        TickFixedDotweens(runtime);
        ++batch;
        still_playing = engine::Unbox<bool>(runtime, runtime.Call(controller, get_playing_m));
        if (!still_playing) {
            break;
        }
        current_frame = engine::Unbox<std::uint32_t>(runtime, runtime.Call(nullptr, get_frame_m));
        if (GetTickCount64() >= budget_deadline) {
            break;
        }
    }

    guard.completed = true;
    in_fast_pump = false;
    headless_frames_since_yield += batch;
    SetControllerPaused(runtime, controller, true);
    if (current_frame >= *step_target_frame || !still_playing) {
        ClearStep();
    }
}

bool BattleDevChannel::Impl::ShouldSuppressFixedUpdate(il2cpp::Runtime&, il2cpp::Object*) const noexcept {
    if (!Enabled() || !commands_enabled) return false;
    if (step_active && step_fast_mode && !in_fast_pump) return true;
    if (step_suppress_burst) return true;
    return false;
}

void BattleDevChannel::Impl::OnBattleFixedUpdate(il2cpp::Runtime& runtime, il2cpp::Object* controller) {
    if (!Enabled() || !commands_enabled || !step_active || step_fast_mode || controller == nullptr) return;
    if (!ControllerPlaying(runtime, controller)) {
        step_suppress_burst = true;
        ClearStep();
        return;
    }
    const auto current_frame = engine::GetBattleCurFrame(runtime);
    if (step_target_frame && current_frame >= *step_target_frame) {
        // Defer SetControllerPaused(true) until BattleDevChannel::Tick() (Update phase)
        // so sibling FixedUpdate scripts (notably DOTweenComponent.FixedUpdate) complete cleanly.
        step_suppress_burst = true;
        step_pending_pause = true;
    }
}

BattleDevChannel::BattleDevChannel() : impl_(std::make_unique<Impl>()) {}
BattleDevChannel::~BattleDevChannel() = default;

void BattleDevChannel::Configure(bool enable_commands, bool enable_diagnostics,
                                 std::uint16_t tcp_port, bool pause_on_start) {
    impl_->commands_enabled = enable_commands;
    impl_->diagnostics_enabled = enable_diagnostics;
    impl_->tcp_port = tcp_port;
    impl_->pause_on_start = pause_on_start;
}

bool BattleDevChannel::Enabled() const noexcept { return impl_->Enabled(); }
bool BattleDevChannel::CommandsEnabled() const noexcept { return impl_->commands_enabled; }
bool BattleDevChannel::DiagnosticsEnabled() const noexcept { return impl_->diagnostics_enabled; }
bool BattleDevChannel::QuitRequested() const noexcept { return impl_->quit_requested; }

void BattleDevChannel::Tick(BattleStartup& battle, il2cpp::Runtime& runtime,
                            const BattleDiagnostics& diagnostics, HANDLE log,
                            const std::function<void(il2cpp::Object*)>& invoke_fixed_update) {
    impl_->Tick(battle, runtime, diagnostics, log, invoke_fixed_update);
}

void BattleDevChannel::PumpFastStep(BattleStartup& battle, il2cpp::Runtime& runtime,
                                    const std::function<void(il2cpp::Object*)>& invoke_fixed_update) {
    impl_->PumpFastStep(battle, runtime, invoke_fixed_update);
}

bool BattleDevChannel::ShouldSuppressFixedUpdate(il2cpp::Runtime& runtime,
                                                 il2cpp::Object* controller) const noexcept {
    return impl_->ShouldSuppressFixedUpdate(runtime, controller);
}

void BattleDevChannel::OnBattleFixedUpdate(il2cpp::Runtime& runtime, il2cpp::Object* controller) {
    impl_->OnBattleFixedUpdate(runtime, controller);
}

}  // namespace ark
