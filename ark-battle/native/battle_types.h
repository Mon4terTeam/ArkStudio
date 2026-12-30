#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <string_view>
#include <type_traits>

namespace ark::il2cpp {
struct Object;
}  // namespace ark::il2cpp

namespace ark::engine {

// ============================================================================
// Startup-verified IL2CPP value-type ABI mirrors (Arknights 2.8.01 Win64).
// All layouts are verified at startup via ARK_VALUE in native_bindings.inl.
// ============================================================================

struct FP {
    static constexpr std::int64_t kOne = 4294967296LL;  // 1LL << 32 (Q32.32)
    static constexpr std::int64_t kMaxRaw = 9223372036854775807LL;
    static constexpr std::int64_t kMinRaw = (-9223372036854775807LL - 1LL);
    std::int64_t raw = 0;

    static constexpr FP Zero() noexcept { return FP{0}; }
    static constexpr FP One() noexcept { return FP{kOne}; }
    static constexpr FP MaxValue() noexcept { return FP{kMaxRaw}; }
    static constexpr FP MinValue() noexcept { return FP{kMinRaw}; }

    static FP FromDouble(double v) noexcept {
        if (!std::isfinite(v)) return Zero();
        return FP{static_cast<std::int64_t>(std::llround(v * static_cast<double>(kOne)))};
    }

    static FP FromFloat(float v) noexcept {
        return FromDouble(static_cast<double>(v));
    }

    static constexpr FP FromInt(std::int32_t v) noexcept {
        return FP{static_cast<std::int64_t>(v) * kOne};
    }

    constexpr double AsDouble() const noexcept {
        return static_cast<double>(raw) / static_cast<double>(kOne);
    }

    constexpr float AsFloat() const noexcept {
        return static_cast<float>(AsDouble());
    }

    constexpr FP operator+(FP rhs) const noexcept { return FP{raw + rhs.raw}; }
    constexpr FP operator-(FP rhs) const noexcept { return FP{raw - rhs.raw}; }
    constexpr FP operator-() const noexcept { return FP{-raw}; }
    constexpr bool operator==(FP rhs) const noexcept { return raw == rhs.raw; }
    constexpr bool operator!=(FP rhs) const noexcept { return raw != rhs.raw; }
    constexpr bool operator<(FP rhs) const noexcept { return raw < rhs.raw; }
    constexpr bool operator<=(FP rhs) const noexcept { return raw <= rhs.raw; }
    constexpr bool operator>(FP rhs) const noexcept { return raw > rhs.raw; }
    constexpr bool operator>=(FP rhs) const noexcept { return raw >= rhs.raw; }

    static constexpr FP Min(FP a, FP b) noexcept { return (a.raw < b.raw) ? a : b; }
    static constexpr FP Max(FP a, FP b) noexcept { return (a.raw > b.raw) ? a : b; }
    static constexpr FP Clamp(FP v, FP lo, FP hi) noexcept { return Min(Max(v, lo), hi); }
    static constexpr FP Floor(FP v) noexcept {
        return FP{static_cast<std::int64_t>(static_cast<std::uint64_t>(v.raw) & 0xFFFFFFFF00000000ULL)};
    }

    // Portable exact Q32.32 multiplication matching Torappu.FP (all uint64 math, zero signed UB).
    static constexpr FP Mul(FP a, FP b) noexcept {
        const std::uint64_t xh = static_cast<std::uint64_t>(a.raw >> 32);
        const std::uint64_t xl = static_cast<std::uint64_t>(a.raw) & 0xFFFFFFFFULL;
        const std::uint64_t yh = static_cast<std::uint64_t>(b.raw >> 32);
        const std::uint64_t yl = static_cast<std::uint64_t>(b.raw) & 0xFFFFFFFFULL;
        const std::uint64_t hi = (xh * yh) << 32;
        const std::uint64_t mid = xh * yl + xl * yh;
        const std::uint64_t lo = (xl * yl) >> 32;
        return FP{static_cast<std::int64_t>(hi + mid + lo)};
    }

    // Portable exact Q32.32 division matching Torappu.FP.op_Division:
    //  - den == 0 returns FP(-1) (raw 0xFFFFFFFF00000000, no exception)
    //  - 33-bit fractional loop + round-to-nearest-half-away-from-zero ((q + 1) >> 1)
    //  - overflow saturates to FP::MaxValue() / FP::MinValue()
    static constexpr FP Div(FP num, FP den) noexcept {
        if (den.raw == 0) return FP{-kOne};
        if (num.raw == 0) return Zero();
        const bool neg = (num.raw < 0) != (den.raw < 0);
        const std::uint64_t a = (num.raw < 0) ? (0ULL - static_cast<std::uint64_t>(num.raw))
                                              : static_cast<std::uint64_t>(num.raw);
        const std::uint64_t b = (den.raw < 0) ? (0ULL - static_cast<std::uint64_t>(den.raw))
                                              : static_cast<std::uint64_t>(den.raw);
        const std::uint64_t q_hi = a / b;
        std::uint64_t rem = a % b;
        std::uint64_t q_lo = 0;
        for (int i = 0; i < 33; ++i) {
            q_lo <<= 1;
            const bool carry = (rem >> 63) != 0;
            rem <<= 1;
            if (carry || rem >= b) {
                rem -= b;
                q_lo |= 1ULL;
            }
        }
        const std::uint64_t rounded_lo = (q_lo + 1ULL) >> 1;
        if (!neg) {
            if (q_hi > 0x7FFFFFFFULL) return MaxValue();
            const std::uint64_t mag = (q_hi << 32) + rounded_lo;
            if (mag > static_cast<std::uint64_t>(kMaxRaw)) return MaxValue();
            return FP{static_cast<std::int64_t>(mag)};
        }
        if (q_hi >= 0x80000000ULL) return MinValue();
        const std::uint64_t mag = (q_hi << 32) + rounded_lo;
        if (mag >= 0x8000000000000000ULL) return MinValue();
        return FP{static_cast<std::int64_t>(0ULL - mag)};
    }
};

struct ObjectPtr {
    il2cpp::Object* obj = nullptr;
    std::uint32_t cached_uid = 0;
    std::uint32_t pad_ = 0;
};

struct AttackInfo {
    std::int32_t damage_type = 0;  // Torappu.Battle.DamageType
    std::int32_t pad_ = 0;
    FP origin_atk{};
    FP atk{};
    FP atk_scale{};
    FP atk_addition{};
};

struct Modifier {
    static constexpr std::int32_t kSkipModifierEventFlag = 128;

    ObjectPtr m_source{};             // 0x00
    ObjectPtr m_target{};             // 0x10
    ObjectPtr m_original_source{};    // 0x20
    FP m_value{};                     // 0x30
    bool ignore_for_sp = false;       // 0x38
    std::uint8_t pad0_[3]{};          // 0x39
    std::int32_t shared_flag_mask = 0;          // 0x3C
    std::int32_t ignore_miss_flag = 0;          // 0x40
    std::int32_t ignore_cancel_reason_mask = 0; // 0x44
    FP real_delta{};                  // 0x48
    FP extra_data{};                  // 0x50
    il2cpp::Object* custom_keys = nullptr;      // 0x58
    std::int32_t target_type = 0;     // 0x60  Modifier.TargetType
    std::int32_t delta_type = 0;      // 0x64  Modifier.DeltaType
    std::int32_t damage_type = 0;     // 0x68  DamageType
    std::int32_t apply_way = 0;       // 0x6C  SourceApplyWay
    std::int32_t cancel_reason = 0;   // 0x70  Modifier.CancelReason
    std::int32_t attack_type = 0;     // 0x74  Modifier.SourceAttackType
    std::int32_t element_type = 0;    // 0x78  ElementType
    std::int32_t pad1_ = 0;           // 0x7C
    FP origin_atk{};                  // 0x80
    FP origin_value{};                // 0x88
    std::int32_t player_side = 0;     // 0x90
    std::int32_t pad2_ = 0;           // 0x94

    bool IsCancelled() const noexcept { return delta_type == 0; }
    bool IsDamage() const noexcept { return target_type == 0 && delta_type == 2; }
    bool IsHeal() const noexcept { return target_type == 0 && delta_type == 1; }
    bool IsElementDamage() const noexcept { return target_type == 5 && delta_type == 2; }
    bool IsElementHeal() const noexcept { return target_type == 5 && delta_type == 1; }
    bool IsSkippedEvent() const noexcept { return (shared_flag_mask & kSkipModifierEventFlag) != 0; }
};

struct ContextSnapshot {
    il2cpp::Object* source = nullptr;       // 0x00
    il2cpp::Object* target = nullptr;       // 0x08
    il2cpp::Object* buff = nullptr;         // 0x10
    il2cpp::Object* ability = nullptr;      // 0x18
    Modifier modifier{};                    // 0x20 (152 bytes -> 0xB8)
    il2cpp::Object* projectile = nullptr;   // 0xB8
    il2cpp::Object* tile = nullptr;         // 0xC0
    il2cpp::Object* main_target = nullptr;  // 0xC8
    AttackInfo atk_info{};                  // 0xD0 (40 bytes -> 0xF8)
    il2cpp::Object* main_buff = nullptr;    // 0xF8
};

struct TileOptions {
    std::int32_t buildable_type = 0;               // 0x00 Torappu.BuildableType
    std::int32_t passable_mask = 0;                // 0x04 Torappu.MotionMask
    bool override_obstacle_like_move_cost = false; // 0x08
    std::uint8_t pad0_[3]{};                       // 0x09
    std::int32_t advanced_build_mask = 0;          // 0x0C Torappu.Battle.AdvancedBuildableMask
    std::int32_t height_type = 0;                  // 0x10 Torappu.TileData+HeightType
    bool force_set_height_type = false;            // 0x14
    std::uint8_t pad1_[3]{};                       // 0x15
};

static_assert(std::is_trivially_copyable_v<FP> && sizeof(FP) == 8 && alignof(FP) == 8);
static_assert(std::is_trivially_copyable_v<ObjectPtr> && sizeof(ObjectPtr) == 16 && alignof(ObjectPtr) == 8);
static_assert(std::is_trivially_copyable_v<AttackInfo> && sizeof(AttackInfo) == 40 && alignof(AttackInfo) == 8 &&
              offsetof(AttackInfo, origin_atk) == 8 && offsetof(AttackInfo, atk_addition) == 32);
static_assert(std::is_trivially_copyable_v<Modifier> && sizeof(Modifier) == 152 && alignof(Modifier) == 8 &&
              offsetof(Modifier, m_value) == 0x30 && offsetof(Modifier, target_type) == 0x60 &&
              offsetof(Modifier, delta_type) == 0x64 && offsetof(Modifier, damage_type) == 0x68 &&
              offsetof(Modifier, cancel_reason) == 0x70 && offsetof(Modifier, attack_type) == 0x74 &&
              offsetof(Modifier, element_type) == 0x78 && offsetof(Modifier, origin_atk) == 0x80 &&
              offsetof(Modifier, player_side) == 0x90);
static_assert(std::is_trivially_copyable_v<ContextSnapshot> && sizeof(ContextSnapshot) == 256 &&
              alignof(ContextSnapshot) == 8 && offsetof(ContextSnapshot, modifier) == 0x20 &&
              offsetof(ContextSnapshot, atk_info) == 0xD0 && offsetof(ContextSnapshot, main_buff) == 0xF8);
static_assert(std::is_trivially_copyable_v<TileOptions> && sizeof(TileOptions) == 24 && alignof(TileOptions) == 4 &&
              offsetof(TileOptions, passable_mask) == 0x04 &&
              offsetof(TileOptions, override_obstacle_like_move_cost) == 0x08 &&
              offsetof(TileOptions, advanced_build_mask) == 0x0C &&
              offsetof(TileOptions, height_type) == 0x10 &&
              offsetof(TileOptions, force_set_height_type) == 0x14);

// ============================================================================
// Strongly-typed enum mirrors (verified against 2.8.01 dump.cs)
// ============================================================================

enum class DamageType : std::int32_t {
    None = 0,
    Physical = 1,
    Magical = 2,
    Pure = 3,
    Heal = 4,
    Element = 5,
};

enum class ElementType : std::int32_t {
    None = 0,
    Sanity = 1,
    Water = 2,
    Fire = 3,
    Dark = 4,
    Anger = 5,
};

enum class SourceApplyWay : std::int32_t {
    None = 0,
    Melee = 1,
    Ranged = 2,
    All = 3,
};

enum class ModifierTargetType : std::int32_t {
    Hp = 0,
    Sp = 1,
    Cost = 2,
    CharacterLimit = 3,
    LifePoint = 4,
    Ep = 5,
    MaxCost = 6,
    MinCost = 7,
    TrySetHpZero = 8,
};

enum class ModifierDeltaType : std::int32_t {
    Cancelled = 0,
    Add = 1,
    Minus = 2,
};

enum class CancelReason : std::int32_t {
    None = 0,
    Unhurtable = 1,
    Miss = 2,
    Blocked = 3,
    BlockedWithDamageNumber = 4,
    Interrupt = 5,
    HitFailed = 6,
    MinusHealth = 7,
};

enum class SourceAttackType : std::int32_t {
    None = 0,
    Normal = 1,
    Splash = 2,
    Buff = 4,
    Addition = 8,
};

enum class MotionMode : std::int32_t {
    Walk = 0,
    Fly = 1,
};

enum class CardState : std::int32_t {
    None = 0,
    Ready = 1,
    Using = 2,
    Respawning = 3,
    Queuing = 4,
};

enum class FinishReason : std::int32_t {
    None = 0,
    ReachExit = 1,
    HpZero = 2,
    Falldown = 3,
    Withdraw = 4,
    DeadlikeWithdraw = 5,
    SilentWithdraw = 6,
    Other = 7,
    HpZeroWithNoSource = 8,
    Replaced = 9,
};

enum class AbilityFinishReason : std::int32_t {
    NormalExit = 0,
    ManualCancel = 1,
    ForcedCancel = 2,
};

inline std::string_view DamageTypeName(std::int32_t v) noexcept {
    switch (static_cast<DamageType>(v)) {
    case DamageType::None: return "NONE";
    case DamageType::Physical: return "PHYSICAL";
    case DamageType::Magical: return "MAGICAL";
    case DamageType::Pure: return "PURE";
    case DamageType::Heal: return "HEAL";
    case DamageType::Element: return "ELEMENT";
    default: return "UNKNOWN";
    }
}

inline std::string_view ElementTypeName(std::int32_t v) noexcept {
    switch (static_cast<ElementType>(v)) {
    case ElementType::None: return "NONE";
    case ElementType::Sanity: return "SANITY";
    case ElementType::Water: return "WATER";
    case ElementType::Fire: return "FIRE";
    case ElementType::Dark: return "DARK";
    case ElementType::Anger: return "ANGER";
    default: return "UNKNOWN";
    }
}

inline std::string_view ApplyWayName(std::int32_t v) noexcept {
    switch (static_cast<SourceApplyWay>(v)) {
    case SourceApplyWay::None: return "NONE";
    case SourceApplyWay::Melee: return "MELEE";
    case SourceApplyWay::Ranged: return "RANGED";
    case SourceApplyWay::All: return "ALL";
    default: return "UNKNOWN";
    }
}

inline std::string_view TargetTypeName(std::int32_t v) noexcept {
    switch (static_cast<ModifierTargetType>(v)) {
    case ModifierTargetType::Hp: return "HP";
    case ModifierTargetType::Sp: return "SP";
    case ModifierTargetType::Cost: return "COST";
    case ModifierTargetType::CharacterLimit: return "CHARCTER_LIMIT";
    case ModifierTargetType::LifePoint: return "LIFE_POINT";
    case ModifierTargetType::Ep: return "EP";
    case ModifierTargetType::MaxCost: return "MAX_COST";
    case ModifierTargetType::MinCost: return "MIN_COST";
    case ModifierTargetType::TrySetHpZero: return "TRY_SET_HP_ZERO";
    default: return "UNKNOWN";
    }
}

inline std::string_view DeltaTypeName(std::int32_t v) noexcept {
    switch (static_cast<ModifierDeltaType>(v)) {
    case ModifierDeltaType::Cancelled: return "CANCELLED";
    case ModifierDeltaType::Add: return "ADD";
    case ModifierDeltaType::Minus: return "MINUS";
    default: return "UNKNOWN";
    }
}

inline std::string_view CancelReasonName(std::int32_t v) noexcept {
    switch (static_cast<CancelReason>(v)) {
    case CancelReason::None: return "NONE";
    case CancelReason::Unhurtable: return "UNHURTABLE";
    case CancelReason::Miss: return "MISS";
    case CancelReason::Blocked: return "BLOCKED";
    case CancelReason::BlockedWithDamageNumber: return "BLOCKED_WITH_DAMAGE_NUMBER";
    case CancelReason::Interrupt: return "INTERRUPT";
    case CancelReason::HitFailed: return "HIT_FAILED";
    case CancelReason::MinusHealth: return "MINUS_HEALTH";
    default: return "UNKNOWN";
    }
}

inline std::string_view AttackTypeName(std::int32_t v) noexcept {
    switch (static_cast<SourceAttackType>(v)) {
    case SourceAttackType::None: return "NONE";
    case SourceAttackType::Normal: return "NORMAL";
    case SourceAttackType::Splash: return "SPLASH";
    case SourceAttackType::Buff: return "BUFF";
    case SourceAttackType::Addition: return "ADDITION";
    default: return "UNKNOWN";
    }
}

inline std::string_view MotionModeName(std::int32_t v) noexcept {
    switch (static_cast<MotionMode>(v)) {
    case MotionMode::Walk: return "WALK";
    case MotionMode::Fly: return "FLY";
    default: return "UNKNOWN";
    }
}

inline std::string_view FinishReasonName(std::int32_t v) noexcept {
    switch (static_cast<FinishReason>(v)) {
    case FinishReason::None: return "NONE";
    case FinishReason::ReachExit: return "REACH_EXIT";
    case FinishReason::HpZero: return "HP_ZERO";
    case FinishReason::Falldown: return "FALLDOWN";
    case FinishReason::Withdraw: return "WITHDRAW";
    case FinishReason::DeadlikeWithdraw: return "DEADLIKE_WITHDRAW";
    case FinishReason::SilentWithdraw: return "SILENT_WITHDRAW";
    case FinishReason::Other: return "OTHER";
    case FinishReason::HpZeroWithNoSource: return "HP_ZERO_WITH_NO_SOURCE";
    case FinishReason::Replaced: return "REPLACED";
    default: return "UNKNOWN";
    }
}

}  // namespace ark::engine
