"""Pure-native declarative CustomEnemySpec schema & curated clean enemy chassis.

Zero hardcoded boss shortcuts (`passives`/`phases`/`skills`/`transitions`/dual-zone AoE).
All custom enemy mechanics are authored natively via `custom_buffs` (full 39-field BuffData +
1,691 ActionNodes), `custom_elements`, `tokens`, and QuickJS-NG scripts.
"""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator

from arkbattle.custom_ops.spec import (
    AcceptanceCriterion,
    AttackProfileSpec,
    CustomBuffSpec,
    CustomElementSpec,
    ExternalSpineSpec,
    ProjectileAuraSpec,
    TokenSpec,
)


CURATED_ENEMY_CHASSIS: list[dict[str, Any]] = [
    {
        "key": "heavy_knight_melee",
        "base_enemy": "enemy_1006_shield",
        "name": "重装防御者（纯净近战骨架）",
        "apply_way": "MELEE",
        "motion": "WALK",
        "recommended_for": "纯净地面近战精英/首领（无残留技能脚本，Spine 移动/攻击/死亡关键帧极稳）",
    },
    {
        "key": "dual_blade_melee",
        "base_enemy": "enemy_1014_rogue",
        "name": "双持剑士（高频近战骨架）",
        "apply_way": "MELEE",
        "motion": "WALK",
        "recommended_for": "高攻速敏捷近战精英/刺客型首领",
    },
    {
        "key": "caster_ranged",
        "base_enemy": "enemy_1011_wizard",
        "name": "术师（远程法术骨架）",
        "apply_way": "RANGED",
        "motion": "WALK",
        "recommended_for": "远程法术精英/法系首领",
    },
    {
        "key": "sniper_ranged",
        "base_enemy": "enemy_1003_cbow",
        "name": "弩手（远程物理骨架）",
        "apply_way": "RANGED",
        "motion": "WALK",
        "recommended_for": "远程物理射手精英/首领",
    },
    {
        "key": "drone_fly",
        "base_enemy": "enemy_1005_yokai",
        "name": "妖怪（空中飞行骨架）",
        "apply_way": "RANGED",
        "motion": "FLY",
        "recommended_for": "常驻空中无人机/飞行首领",
    },
    {
        "key": "slime_minion",
        "base_enemy": "enemy_1007_slime",
        "name": "源石虫（轻量召唤物骨架）",
        "apply_way": "MELEE",
        "motion": "WALK",
        "recommended_for": "召唤仆从或快速近战小怪",
    },
]


class EnemyChassisSpec(BaseModel):
    base_enemy: str = ""
    external_spine: ExternalSpineSpec | None = Field(
        default=None,
        description="Optional raw Spine 3.8 files (zero-chassis Enemy prototype; no vanilla enemy AB required)",
    )
    apply_way: Literal["MELEE", "RANGED", "ALL"] = "MELEE"
    motion: Literal["WALK", "FLY"] = "WALK"
    level_type: Literal["NORMAL", "ELITE", "BOSS"] = "BOSS"
    range_radius: float = -1.0
    view_radius: float = -1.0
    life_point_reduce: int = 2
    side_type_index: Literal["ALLY", "ENEMY", "NEUTRAL"] | int = "ENEMY"
    specific_block_mask: str | int = "NONE"
    can_not_exit: bool = False
    not_count_in_total: bool = False
    mark_unharmful: bool = False
    dont_log_in_stats: bool = False
    enemy_tags: list[str] = Field(default_factory=list)

    model_config = {"extra": "ignore"}

    @model_validator(mode="after")
    def _default_base_enemy(self) -> "EnemyChassisSpec":
        if not self.base_enemy and self.external_spine is None:
            self.base_enemy = "enemy_1006_shield"
        return self


class EnemyStatsSpec(BaseModel):
    max_hp: int = 60000
    atk: int = 900
    def_: int = Field(650, alias="def")
    magic_resistance: float = 35.0
    move_speed: float = 0.55
    attack_speed: float = 100.0
    base_attack_time: float = 2.4
    block_cnt: int = 0
    mass_level: int = 6
    hp_recovery_per_sec: float = 0.0
    ep_damage_resistance: float = 0.0
    ep_resistance: float = 0.0
    stun_immune: bool = False
    silence_immune: bool = False
    sleep_immune: bool = False
    frozen_immune: bool = False
    levitate_immune: bool = False
    immunes: list[str] = Field(default_factory=list, description="Additional AbnormalFlag immunes via OnBorn buff")

    model_config = {"populate_by_name": True, "extra": "ignore"}


class CustomEnemySpec(BaseModel):
    schema_version: str = Field("ark-custom-enemy-v1", alias="schema")
    id: str = Field(..., pattern=r"^enemy_custom_[a-z0-9_]+$")
    name: str
    appellation: str = "CUSTOM"
    description: str = ""
    chassis: EnemyChassisSpec = Field(default_factory=EnemyChassisSpec)
    stats: EnemyStatsSpec = Field(default_factory=EnemyStatsSpec)
    base_attack: AttackProfileSpec | None = Field(
        default=None,
        description="Optional native attack profile for zero-chassis external_spine enemies",
    )
    on_born_buff_keys: list[str] = Field(
        default_factory=list,
        description="Custom or official buff keys attached to enemy OnBorn",
    )
    projectile_auras: list[ProjectileAuraSpec] = Field(
        default_factory=list,
        description="Native Torappu.Battle.Abilities.ProjectileAuraAbility specs attached to enemy _commonAbilities",
    )
    custom_buffs: list[CustomBuffSpec] = Field(default_factory=list)
    custom_elements: list[CustomElementSpec] = Field(
        default_factory=list,
        description="Declarative custom elemental injuries (#6+, element_id >= 100) registered natively by C++ CustomEpSystem",
    )
    tokens: list[TokenSpec] = Field(
        default_factory=list,
        description="Custom tokens/traps spawned by this enemy/boss",
    )
    script: str = Field(
        default="",
        description="Optional QuickJS-NG ES2023 script for multi-phase state machines & custom enemy behaviors.",
    )
    script_file: str | None = Field(
        default=None,
        description="Path to external QuickJS-NG .js file (single source of truth; preferred over inline script).",
    )
    extra_tokens: list[str] = Field(default_factory=list, description="Official token/trap IDs preloaded for AB closure")
    extra_projectiles: list[str] = Field(default_factory=list, description="Official projectile keys preloaded for AB closure")
    extra_enemies: list[str] = Field(default_factory=list, description="Official summoned enemy IDs preloaded for AB closure")
    extra_effects: list[str] = Field(default_factory=list, description="Official effect keys preloaded for AB closure")
    external_assets: dict[str, str | dict[str, str]] = Field(
        default_factory=dict,
        description="External Unity AssetBundle assets loaded via AssetBundle.LoadFromFile (logical_path -> bundle_path or {bundle_path, asset_name})",
    )
    ab_dependencies: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional explicit AB dependency hints (merged with auto-detected BuffDB/token/projectile/enemy deps)",
    )
    design_notes: str | list[str] | dict[str, Any] = ""
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)

    model_config = {"populate_by_name": True, "extra": "ignore"}


EnemySpec = CustomEnemySpec


ENEMY_AUTHORING_PRIMITIVES_DOC: list[dict[str, Any]] = [
    {
        "layer": "native_buff",
        "kind": "custom_buffs + on_born_buff_keys",
        "summary": "Attach full 39-field Torappu.BuffData & any of 1,691 official ActionNodes directly on enemy spawn.",
    },
    {
        "layer": "native_element",
        "kind": "custom_elements",
        "summary": "Register custom elemental injuries (#6+, element_id >= 100) via native C++ CustomEpSystem.",
    },
    {
        "layer": "native_token",
        "kind": "tokens",
        "summary": "Define enemy-associated custom tokens/traps injected natively by C++ CustomInjector.",
    },
    {
        "layer": "script_engine",
        "kind": "script_file / QuickJS-NG",
        "summary": "Author multi-phase rebirths (beforeSetHp), periodic flight (setMotionMode), summons (createEnemy), and custom boss state machines in strict-typed ES2023 JS.",
    },
]
