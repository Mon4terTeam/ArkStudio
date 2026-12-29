#pragma once

#include "protocol.h"

#include <cstdint>
#include <filesystem>
#include <memory>
#include <string_view>

namespace ark::il2cpp {
class Runtime;
struct Object;
}  // namespace ark::il2cpp

namespace ark {
struct BattleConfiguration;

// 常驻战斗入口。所有方法必须由同一 Unity 主线程调用。
// data_directory 是已准备的 ArkStudioPlayer_Data，所有资源读取均留在原版加载器内。
class BattleStartup final {
public:
    explicit BattleStartup(void* log = nullptr);
    ~BattleStartup();
    BattleStartup(const BattleStartup&) = delete;
    BattleStartup& operator=(const BattleStartup&) = delete;

    // configuration_path 为空时仅初始化公共环境，等待首场准备记录。
    void Begin(il2cpp::Runtime& runtime, std::string_view data_directory,
               const std::filesystem::path& configuration_path,
               const std::filesystem::path& records_directory);
    void Tick();
    il2cpp::Object* ObservedController() const noexcept;
    il2cpp::Object* LuaEnvironment() const noexcept;
    il2cpp::Object* ExecuteLua(std::string_view source, std::string_view chunk_name = "ArkSandbox.Eval");
    // 在原版 StormManager.Init 的热修复分派前写入风向，不替换官方 Lua 委托。
    bool PopulateOpeningWind(il2cpp::Object* system);
    // 重开只接受已完成原版终局演出的 Finished；清理在后续 Update 执行。
    bool Restart();
    // 仅无会话的 EnvironmentReady 可用；可提交已准备的新场，空路径复用当前配置。
    // fast_opening 为 opt-in：跳过原版 2.34s 开场幕布动画，仍经官方 _OnComplete -> StartGame 链路开战。
    bool Start(const std::filesystem::path& prepared_battle = {}, bool fast_opening = false);
    bool ExtendResources(const std::filesystem::path& record);
    // 主动结束不伪造胜负；自然终局仍须等待演出完成。
    // fast_cleanup 为 opt-in：同场景连续切换跳过冗余 UnloadUnusedAssets/FullGC（每 8 次自动完整 GC）。
    bool End(bool fast_cleanup = false);
    // Unity 主线程确认当前可交互的原版失败面板。
    bool ConfirmFailure();

    std::uint64_t SessionNumber() const noexcept;
    bool PresentationComplete() const noexcept;
    bool FailureConfirmationReady() const noexcept;
    bool EnvironmentReady() const noexcept;
    const BattleConfiguration& Configuration() const noexcept;
    std::string_view LastRequestError() const noexcept;
    std::string_view LastRecordPath() const noexcept;
    std::uint64_t LastRecordedSession() const noexcept;
    std::string_view LastRecordedOutcome() const noexcept;
    // 必须在 IL2CPP domain 关闭前调用，释放本接入持有的托管根。
    void Shutdown();

    BattleStartupState State() const noexcept;
    std::string_view LastStep() const noexcept;
    std::string_view LastError() const noexcept;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace ark
