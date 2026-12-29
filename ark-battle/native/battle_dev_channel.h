#pragma once

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <cstdint>
#include <functional>
#include <memory>

namespace ark::il2cpp {
class Runtime;
struct Object;
}  // namespace ark::il2cpp

namespace ark {

class BattleDiagnostics;
class BattleStartup;

// Local loopback TCP dev channel activated via --dev-port (plus --enable-battle-commands /
// --enable-diagnostics). Services newline-delimited JSON requests on 127.0.0.1:<port>
// (max request 4 MiB, max response 1 MiB).
class BattleDevChannel final {
public:
    BattleDevChannel();
    ~BattleDevChannel();
    BattleDevChannel(const BattleDevChannel&) = delete;
    BattleDevChannel& operator=(const BattleDevChannel&) = delete;

    void Configure(bool enable_commands, bool enable_diagnostics,
                   std::uint16_t tcp_port = 0, bool pause_on_start = false);
    bool Enabled() const noexcept;
    bool CommandsEnabled() const noexcept;
    bool DiagnosticsEnabled() const noexcept;
    bool QuitRequested() const noexcept;

    // Invoked on the Unity main thread from OnSplashUpdate: services TCP commands,
    // handles auto-pause / idle throttling, and cleans up step state on early battle end.
    void Tick(BattleStartup& battle, il2cpp::Runtime& runtime,
              const BattleDiagnostics& diagnostics, HANDLE log,
              const std::function<void(il2cpp::Object*)>& invoke_fixed_update = {});

    // Deterministic fast-step pump: advances vanilla BattleController.FixedUpdate in batches
    // directly up to the exact target frame.
    void PumpFastStep(BattleStartup& battle, il2cpp::Runtime& runtime,
                      const std::function<void(il2cpp::Object*)>& invoke_fixed_update);

    // Invoked at BattleController::FixedUpdate entry to suppress stray Unity bursts beyond target frame.
    bool ShouldSuppressFixedUpdate(il2cpp::Runtime& runtime, il2cpp::Object* controller) const noexcept;

    // Invoked after vanilla BattleController::FixedUpdate returns to pause upon reaching target frame.
    void OnBattleFixedUpdate(il2cpp::Runtime& runtime, il2cpp::Object* controller);

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace ark
