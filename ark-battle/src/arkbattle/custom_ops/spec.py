"""Pure-native declarative CustomOperatorSpec / UnitSpec schema & L1 ActionNode macro catalog.

Strictly mirrors official Arknights 2.8.01 types (`Torappu.BuffData`, `AttributeModifierData`,
`AttributeModifier`, `BuffTemplate`, `AuraAbility`, `BasicSkill` subclasses, `ActionNode`)
with zero private abstractions, zero dirty skill carriers, and zero operator-specific shortcuts.
"""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator


class RangeSpec(BaseModel):
    mode: Literal["preset", "grid"] = "preset"
    range_id: str | None = "1-1"
    grids: list[list[int]] = Field(
        default_factory=list,
        description="List of [row_offset, col_offset] (or {'row': r, 'col': c} dicts) relative to operator facing RIGHT",
    )

    @field_validator("grids", mode="before")
    @classmethod
    def _coerce_grids(cls, v: Any) -> Any:
        if not isinstance(v, list):
            return v
        out = []
        for item in v:
            if isinstance(item, dict) and "row" in item and "col" in item:
                out.append([int(item["row"]), int(item["col"])])
            else:
                out.append(item)
        return out


class StatsSpec(BaseModel):
    max_hp: int = 2000
    atk: int = 500
    def_: int = Field(500, alias="def")
    magic_resistance: float = 0.0
    cost: int = 18
    block_cnt: int = 2
    base_attack_time: float = 1.2
    attack_speed: float = 100.0
    respawn_time: int = 70
    taunt_level: int = 0
    hp_recovery_per_sec: float = 0.0
    sp_recovery_per_sec: float = 1.0
    max_deploy_count: int = 1
    stun_immune: bool = False
    silence_immune: bool = False
    sleep_immune: bool = False
    frozen_immune: bool = False
    levitate_immune: bool = False
    immunes: list[str] = Field(default_factory=list, description="Additional AbnormalFlag names e.g. STUNNED, FROZEN, SILENCED")

    model_config = {"populate_by_name": True, "extra": "ignore"}


class SkinAnimationSpec(BaseModel):
    """Exact 1:1 mapping of vanilla `Torappu.Battle.SpineAnimator+AnimationData`."""
    anim_key: str
    anim_name: str
    loop: bool = False
    speed: float = 1.0
    ignore_missing: bool = False


class SkinMixSettingSpec(BaseModel):
    """Exact 1:1 mapping of vanilla `Torappu.Battle.SpineAnimator+CustomMixAnimSetting`."""
    source_anim_name: str = ""
    target_anim_name: str
    mix_anim_name: str
    illegal_source_anim_name: str = ""
    illegal_target_anim_name: str = ""
    accept_all_source: bool = False


class ExternalSpineSpec(BaseModel):
    """Self-contained raw external Spine 3.8 asset descriptor (loaded from package files relative to manifest dir)."""
    skeleton_file: str = Field(..., description="Relative path to Spine 3.8 .skel (binary) or .json (text) skeleton file")
    atlas_file: str = Field(..., description="Relative path to Spine .atlas / .atlas.txt file")
    textures: list[str] = Field(..., min_length=1, description="Relative path(s) to PNG atlas page texture(s)")
    scale: float = Field(0.01, gt=0.0, description="Spine SkeletonDataAsset.scale (default 0.01)")
    graphic_scale: float = Field(0.27, gt=0.0, description="Root Graphic Transform.localScale (default 0.27)")
    graphic_offset: list[float] = Field(default_factory=lambda: [0.0, -0.20, -0.06], min_length=3, max_length=3)
    default_face: Literal["RIGHT", "LEFT"] | int = Field("RIGHT", description="FaceSwitcher._defaultLOrR (RIGHT=1, LEFT=3)")
    muzzle_pos: list[float] = Field(default_factory=lambda: [0.0, 1.5, 0.0], min_length=3, max_length=3)
    hit_pos: list[float] = Field(default_factory=lambda: [0.0, 1.3, 0.0], min_length=3, max_length=3)
    head_pos: list[float] = Field(default_factory=lambda: [0.0, 3.0, -0.2], min_length=3, max_length=3)
    straight_alpha: bool = Field(False, description="True if PNG textures use straight alpha (CPU-premultiplied on load)")
    initial_skin: str = Field("", description="Optional initial Spine skin name (empty = 'default')")
    animations: list[SkinAnimationSpec] = Field(default_factory=list)
    mix_settings: list[SkinMixSettingSpec] = Field(default_factory=list)

    model_config = {"extra": "ignore"}


class ChannelingAnimSpec(BaseModel):
    """Exact 1:1 mapping of vanilla `Torappu.Battle.Abilities.ThreePartChannelingAnimation`."""
    begin_anim: str = ""
    loop_anim: str = ""
    end_anim: str = ""
    play_idle_anim_in_the_end: bool = False


class ReplaceAnimPairSpec(BaseModel):
    """Exact 1:1 mapping of vanilla `Torappu.Battle.SimpleUnitAnimatorHooker+ReplacePair`."""
    from_anim_key: str
    to_anim_key: str


class AnimatorHookerSpec(BaseModel):
    """Exact 1:1 mapping of vanilla `Torappu.Battle.SimpleUnitAnimatorHooker` on `UnitMode[1]`."""
    exclude_anim_keys: list[str] = Field(default_factory=list)
    replace_anim_pairs: list[ReplaceAnimPairSpec] = Field(default_factory=list)


class ChassisSpec(BaseModel):
    base_operator: str = ""
    skin_id: str | None = None
    avatar_file: str = ""
    portrait_file: str = ""
    external_spine: ExternalSpineSpec | None = None
    skin_animations: list[SkinAnimationSpec] = Field(default_factory=list)
    skin_mix_settings: list[SkinMixSettingSpec] = Field(default_factory=list)
    profession: Literal["WARRIOR", "SNIPER", "TANK", "MEDIC", "SUPPORT", "CASTER", "SPECIAL", "PIONEER"] = "WARRIOR"
    sub_profession_id: str = "primguard"
    position: Literal["MELEE", "RANGED", "ALL"] = "MELEE"
    occupy_deploy_cnt: bool = True
    need_specify_direction: bool = True
    exclude_occupied_by_walk_enemy: bool = False
    withdraw_cost_recover_ratio: float = 0.5
    max_withdraw_cost_ratio_of_raw_cost: float = 1.0
    motion_mode: Literal["WALK", "FLY"] = "WALK"
    block_mode: Literal["WALK", "FLY"] = "WALK"

    model_config = {"extra": "ignore"}


class AttrModifierSpec(BaseModel):
    """Exact 5-field mapping of `Torappu.AttributeModifierData.AttributeModifier`."""
    attribute_type: str | int = Field(..., description="AttributeType enum name or int (e.g. ATK, DEF, MAX_HP, ATTACK_SPEED, MAGIC_RESISTANCE, BLOCK_CNT)")
    formula_item: Literal["ADDITION", "MULTIPLIER", "FINAL_ADDITION", "FINAL_SCALER"] | int = Field(
        "MULTIPLIER",
        description="AttributeModifierData.AttributeModifier.FormulaItemType (ADDITION=0, MULTIPLIER=1, FINAL_ADDITION=2, FINAL_SCALER=3)",
    )
    value: float = 0.0
    load_from_blackboard: bool = False
    fetch_base_value_from_source_entity: bool = False


class ActionBlockSpec(BaseModel):
    """L1 direct ActionNode shorthand OR L2a schema-validated raw native `Torappu.Battle.Action.Nodes.*`."""
    kind: str = Field(
        ...,
        description=(
            "Direct ActionNode shorthand (evade, atk_scale_up, damage_scale, fixed_damage, atk_damage, "
            "element_damage_by_atk, element_damage_by_dealt, convert_damage_if_ep_break, heal_by_dealt, "
            "apply_buff, remove_buff, modify_sp, filter_damage_type, always_next, if_not) OR 'raw_node'"
        ),
    )
    node_type: str | None = None
    fields: dict[str, Any] = Field(default_factory=dict)

    model_config = {"extra": "allow"}


class CustomElementSpec(BaseModel):
    """Declarative custom elemental injury (#6+, element_id >= 100) registered natively by C++ CustomEpSystem."""
    key: str = Field(..., pattern=r"^[a-z][a-z0-9_]{1,47}$", description="Unique lowercase key e.g. 'disorder', 'erosion'")
    char_break_duration: float = Field(10.0, ge=0.0, description="Ally operator break recovery duration in seconds (0 = instant recovery)")
    enemy_break_duration: float = Field(10.0, ge=0.0, description="Enemy break recovery duration in seconds (0 = instant recovery)")
    char_break_buffs: list[str] = Field(default_factory=list, description="Buff keys attached to ally operator on break")
    enemy_break_buffs: list[str] = Field(default_factory=list, description="Buff keys attached to enemy on break")
    max_ep_override: float = Field(0.0, ge=0.0, description="0 = follow entity.get_maxEp() (1000 normal/elite, 2000 boss + dynamic MAX_EP)")
    break_damage: float = Field(0.0, ge=0.0, description="Fallback instant break burst damage on both sides")
    char_break_damage: float | None = Field(None, ge=0.0, description="Instant break burst damage on ally break (overrides break_damage)")
    enemy_break_damage: float | None = Field(None, ge=0.0, description="Instant break burst damage on enemy break (overrides break_damage)")
    break_damage_type: Literal["PHYSICAL", "MAGICAL", "PURE", "HEAL", "ELEMENT"] | int = Field(
        "ELEMENT",
        description="DamageType enum name or int for instant break burst damage (default ELEMENT=5)",
    )
    healable: bool = Field(True, description="Whether vanilla Wandering Medics heal this bar")
    natural_recovery: bool = Field(True, description="Whether EP_RECOVERY_PER_SEC recovers this bar")
    respect_ep_resistance: bool = Field(True, description="Whether BattleFormula.CalculateElementDamage (EP_RESISTANCE + 5% floor) applies")
    ui_color: str | list[float] | None = Field(None, description="Overhead EP ring color (#RRGGBB/#RRGGBBAA or [r,g,b(,a)] in 0..1)")
    ui_break_color: str | list[float] | None = Field(None, description="Overhead EP break-burst color (#RRGGBB/#RRGGBBAA or [r,g,b(,a)] in 0..1)")
    ui_icon_path: str = Field("", description="Optional PNG path for overhead circular EP ring center icon (monochrome white silhouette)")


class CustomBuffSpec(BaseModel):
    """Full 39-field `Torappu.BuffData` + 6-field `AttributeModifierData` + 5-field `AttributeModifier` + `BuffTemplate.effectKey`."""
    buff_key: str
    load_from_db: bool = False
    is_durable_buff: bool = False
    is_damage_missable: bool = False
    is_silenceable: bool = False
    is_stunnable: bool = False
    is_freezable: bool = False
    is_levitatable: bool = False
    is_ground_boundable: bool = False
    status_resistable: str | int = Field("AUTOMATIC", description="BuffData.StatusResistable: NO=0, YES=1, AUTOMATIC=2")
    template_key: str = Field("", description="Empty = auto in C++ (`buff_key` if custom events/effect_key, else 'empty')")
    effect_key: str = Field("", description="BuffTemplate.effectKey")
    disable_override: bool = False
    override_key: str = Field("", description="Empty = `buff_key`")
    override_type: str | int = Field("UNIQUE", description="BuffData.OverrideType: DEFAULT=0, STACK=1, UNIQUE=2, EXTEND=3, EXTEND_TIME=4")
    max_stack_cnt: int = Field(1, ge=-1)
    refresh_remaining_time_when_stack_max: bool = False
    clear_all_stack_cnt_when_time_up: bool = False
    max_valid_stack_cnt: int = -1
    independent_character_source: bool = False
    override_effect_key: str = ""
    override_on_event_priority: bool = False
    on_event_priority: str | int = Field(
        "DEFAULT",
        description="BuffData.OnEventPriority: HIGHER_PRIORITY=2000, HIGH_PRIORITY=1000, DEFAULT=0, LOW_PRIORITY=-1000, LOWER_PRIORITY=-2000, LOWEST_PRIORITY=-3000, TITI_DOZE_PRIORITY=-4000",
    )
    audio_signal: str = ""
    life_time_type: str | int = Field("INFINITY", description="LifeType: IMMEDIATELY=0, LIMITED=1, INFINITY=2, CUSTOM=3")
    take_snapshot_when_extend: bool = False
    duration_key: str = ""
    remaining_time_key: str = ""
    life_time: float = 0.0
    trigger_life_type: str | int | None = Field(None, description="LifeType enum or None (-1 = auto in C++)")
    trigger_cnt: int = 0
    trigger_interval: float | None = Field(None, description="Interval in seconds or None (-1.0 in manifest)")
    wait_first_trigger_interval: bool = False
    first_trigger_interval: float | None = Field(None, description="First trigger interval in seconds or None (-1.0 in manifest)")
    priority: int = -1
    priority_bb_keys: list[str] = Field(default_factory=list)
    strip_blackboard_params_with_buff_key: bool = False
    enable_init_direction_from_source: bool = False

    # All 6 Torappu.AttributeModifierData fields
    attr_modifiers: list[AttrModifierSpec] = Field(default_factory=list)
    abnormal_flags: list[str | int] = Field(default_factory=list)
    abnormal_immunes: list[str | int] = Field(default_factory=list)
    abnormal_antis: list[str | int] = Field(default_factory=list)
    abnormal_combos: list[str | int] = Field(default_factory=list, description="AbnormalCombo: SLEEPING=0, SHELTERING=1, ISOLATE=2, NIGHTMARE=3")
    abnormal_combo_immunes: list[str | int] = Field(default_factory=list)

    blackboard: dict[str, float | int | str] = Field(default_factory=dict)
    events: dict[str, list[dict[str, Any]]] = Field(
        default_factory=dict,
        description="Map of Buff.Event enum name (e.g. ON_BUFF_START, ON_TAKE_DAMAGE, ON_AFTER_OUTPUT_DAMAGE) -> list of ActionBlockSpec dicts",
    )


class AuraSpec(BaseModel):
    """Pure native `Torappu.Battle.Abilities.AuraAbility` descriptor."""
    id: str
    ability_class: Literal[
        "CharacterNonPhysicsAuraAbility",
        "GlobalAuraAbility",
        "AuraAbilityRealCheck",
        "AuraAbility",
    ] | None = None
    active_when: Literal["always", "skill_active"] = "always"
    range_mode: Literal["attack_range", "global"] = "attack_range"
    use_owner_attack_range: bool | None = None
    range_id: str = ""
    range: RangeSpec | None = None
    target_side: str | int = Field("ALLY", description="SideType: ALLY, ENEMY, BOTH_ALLY_AND_ENEMY, NEUTRAL, ALL")
    target_motion: str | int = Field("ALL", description="MotionMask: WALK_ONLY, FLY_ONLY, ALL")
    target_category: str | int = Field("DEFAULT", description="EntityCategory: NONE=0, DEFAULT=1, TRAP_OR_ITEM=2, OBSTACLE=4")
    self_option: Literal["DEFAULT", "INCLUDE", "EXCLUDE"] | int = Field(
        "INCLUDE",
        description="AuraAbility.SelfOption: DEFAULT=0, INCLUDE=1, EXCLUDE=2",
    )
    remove_when_target_leave: bool = True
    remove_when_detached: bool = True
    listen_unit_reborn_event: bool = True
    force_tick: bool | None = None
    target_options: dict[str, Any] | None = None
    interval: float = 0.0
    buff_keys: list[str] = Field(default_factory=list)
    passive_buff_keys: list[str] = Field(default_factory=list)
    effects: list[str] = Field(default_factory=list)

    model_config = {"extra": "ignore"}


class ProjectileAuraSpec(BaseModel):
    """Pure native `Torappu.Battle.Abilities.ProjectileAuraAbility` descriptor."""
    id: str
    active_when: Literal["always", "skill_active"] = "always"
    radius: float = Field(0.0, ge=0.0, description=">0 attaches native CircleRange + CircleCollider2D(radius)")
    offset: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], description="Unity Transform.localPosition [x, y, z] of the aura GameObject")
    range_id: str = Field("", description="Non-empty attaches native ConstBoxRange(_rangeId)")
    target_side: str | int = Field("ENEMY", description="Relative SideType (ENEMY = hostile to owner)")
    verify_projectile_type: bool = False
    projectile_type: int = 0
    graphic_exclude: bool = False
    projectile_keys: list[str] = Field(default_factory=list)
    only_source_is_me: bool = False
    effects: list[str] = Field(default_factory=list)
    move_scale: float | None = Field(None, description="Optional vanilla ProjectileMoveScaleBehaviour._moveScale")
    attract_to_owner: bool = False
    eliminate_on_exit: bool = False
    keep_alive_if_trace_target: bool = False
    prob_eliminate: bool = False
    eliminate_on_enter: bool = True
    effect_on_eliminate_pos: str = ""
    audio_signal_when_eliminate: str = ""

    model_config = {"extra": "ignore"}


class TalentSpec(BaseModel):
    """Pure native operator/token Talent descriptor (1:1 with Torappu.TalentData)."""
    id: str
    name: str
    description: str = ""
    range_id: str = ""
    range: RangeSpec | None = None
    token_key: str = Field(
        "",
        description="Maps 1:1 to TalentData.tokenKey (native host-bound token instantiated by BattleDataConverter)",
    )
    buff_keys: list[str] = Field(default_factory=list, description="Custom or official buff keys attached OnBorn")
    auras: list[AuraSpec] = Field(default_factory=list, description="Passive native AuraAbility list active while on field")


class SpSpec(BaseModel):
    type: Literal[
        "INCREASE_WITH_TIME",
        "INCREASE_WHEN_ATTACK",
        "INCREASE_WHEN_TAKEN_DAMAGE",
        "ATTACK_OR_DAMAGE",
        "PASSIVE",
        "NONE",
    ] = "INCREASE_WITH_TIME"
    init: int = 15
    cost: int = 35
    max_charge: int = 1
    increment: float = 1.0


class AttackProfileSpec(BaseModel):
    """Pure native attack & target-selector overrides (zero fake multi-hit or splash wrappers).

    `ignore_camouflage` maps strictly 1:1 to `AdvancedSelector._forceIgnoreCamouflage`
    (use `target_options` for anti-invisible).
    """
    ability_class: Literal["MeleeAttack", "RangedAttack", "Heal", "RangedHeal", "EmptyAbility"] | None = None
    range: RangeSpec | None = None
    max_targets: int | None = None
    max_targets_by_block: bool = False
    limit_target_num: bool | None = Field(
        None,
        description="Maps to AdvancedSelector._limitTargetNum (False -> unlimited-target AoE)",
    )
    use_blocked_selector: bool | None = None
    keep_target: bool | None = None
    target_motion: Literal["WALK_ONLY", "FLY_ONLY", "ALL"] | None = None
    target_side: Literal["ALLY", "ENEMY", "BOTH_ALLY_AND_ENEMY"] | None = None
    target_priority: str | None = Field(
        None,
        description="FilterUtil.FilterType name e.g. HATRED_DES, HATRED_DES_FLY_FIRST, DEF_DES, HP_RATIO_ASC, ALL",
    )
    ignore_camouflage: bool | None = Field(
        None,
        description="Maps strictly 1:1 to AdvancedSelector._forceIgnoreCamouflage (use target_options for anti-invisible)",
    )
    target_options: dict[str, Any] | None = None
    damage_type: Literal["PHYSICAL", "MAGICAL", "PURE", "HEAL", "ELEMENT"] | None = None
    atk_scale: float | None = None
    atk_scale_key: str | None = None
    projectile_key: str | None = None
    anim_key: str | None = None
    wait_for_attack_event: bool | None = Field(
        None,
        description="Maps 1:1 to EasyToStartAbility._waitForAttackEvent (default True; False fires on preDelay without Spine Attack keyframe)",
    )
    has_no_action_node: bool | None = Field(
        None,
        description="Maps 1:1 to Heal._hasNoActionNode (True suppresses default single-target ApplyHeal node on Heal abilities)",
    )
    reset_attack_cd: bool = False
    disable_combat_attack: bool = False
    combat_attack: AttackProfileSpec | None = None

    model_config = {"extra": "ignore"}


AttackProfileSpec.model_rebuild()


class ReplacementAttackSpec(BaseModel):
    """Native attack ability synthesized for `ReplacementSkill` (`Torappu.Battle.ReplacementSkillFixed`)."""
    ability_class: Literal["MeleeAttack", "MultiMeleeAttack", "RangedAttack", "MultiRangedAttack"] = "MeleeAttack"
    damage_type: Literal["PHYSICAL", "MAGICAL", "PURE", "HEAL", "ELEMENT"] | int = "PHYSICAL"
    atk_scale: float = 1.0
    element_damage_type: Literal["NONE", "SANITY", "WATER", "FIRE", "DARK", "ANGER"] | int = "NONE"
    ep_damage_ratio: float = 0.0
    additional_times: int = Field(0, ge=0)
    trigger_delta: float = Field(0.1, ge=0.0)
    split_damage: bool = False
    projectile_key: str = ""
    anim_key: str = "Attack"
    active_buff_keys: list[str] = Field(default_factory=list)


class SkillSpec(BaseModel):
    """Pure native `Torappu.Battle.BasicSkill` subclass descriptor (e.g. `CastSkill`, `ReplacementSkillFixed`; zero dirty skill carriers)."""
    slot: int = Field(1, ge=1, le=3)
    id: str
    name: str
    description: str = ""
    icon_id: str = ""
    icon_file: str = ""
    override_token_key: str = Field(
        "",
        description="Maps 1:1 to CharacterData.MainSkill.overrideTokenKey (native skill-bound token swap in BattleDataConverter)",
    )
    skill_class: Literal[
        "CastSkill",
        "CastSkillWithLimitTimes",
        "CastSkillWithSuspendable",
        "ToggleSkill",
        "ReplacementSkill",
        "PassiveSkill",
    ] = "CastSkill"
    skill_type: Literal["PASSIVE", "MANUAL", "AUTO"] = "MANUAL"
    sp: SpSpec = Field(default_factory=SpSpec)
    duration_type: Literal["NONE", "AMMO"] = "NONE"
    duration: float | None = None
    ammo_count: int = Field(0, ge=0)
    can_discard_remaining: bool = True
    check_buff_early_finish: bool = False
    allow_no_target: bool = True
    is_overload_skill: bool = False
    play_skill_begin_anim: bool = False
    switch_to_state: bool = False
    check_finished_buff_when_stop_affect: bool = False
    recover_sp_if_target_dead: bool = True
    cancel_if_search_target_failed: bool = False
    restart_fsm_on_end: bool = False
    skill_level: int | None = None
    range: RangeSpec | None = None
    buff_keys: list[str] = Field(default_factory=list)
    passive_buff_keys: list[str] = Field(default_factory=list)
    during_buff_keys: list[str] = Field(default_factory=list)
    after_buff_keys: list[str] = Field(default_factory=list)
    discard_buff_keys: list[str] = Field(default_factory=list)
    begin_effects: list[str] = Field(default_factory=list)
    blackboard: dict[str, float | int | str] = Field(default_factory=dict)
    auras: list[AuraSpec] = Field(default_factory=list)
    projectile_auras: list[ProjectileAuraSpec] = Field(default_factory=list)
    replacement_attack: ReplacementAttackSpec | None = None
    attack_override: AttackProfileSpec | None = None
    channeling_anim: ChannelingAnimSpec | None = None
    animator_hooker: AnimatorHookerSpec | None = None


_TOKEN_STATS_DEFAULTS: dict[str, Any] = {
    "max_hp": 2000,
    "atk": 0,
    "def": 200,
    "magic_resistance": 10.0,
    "cost": 6,
    "block_cnt": 0,
    "base_attack_time": 1.5,
    "respawn_time": 15,
}

_TRAP_STATS_DEFAULTS: dict[str, Any] = {
    "max_hp": 1000,
    "atk": 0,
    "def": 0,
    "magic_resistance": 0.0,
    "cost": 5,
    "block_cnt": 0,
    "base_attack_time": 1.5,
    "respawn_time": 5,
}


class TokenSpec(BaseModel):
    """Operator-owned or stage custom Summon/Token (`manifest.tokens[]`)."""
    id: str
    name: str = ""
    description: str = ""
    trait_description: str = ""
    base_token: str = ""
    skin_id: str | None = None
    avatar_file: str = ""
    portrait_file: str = ""
    external_spine: ExternalSpineSpec | None = None
    skin_animations: list[SkinAnimationSpec] = Field(default_factory=list)
    skin_mix_settings: list[SkinMixSettingSpec] = Field(default_factory=list)
    root_class: Literal["Token", "Trap"] = "Token"
    is_trap: bool = False
    hidden: bool = False
    token_or_host_key: str = ""
    recharge_only_once: bool = True
    is_infinity: bool = False
    withdrawable: bool = True
    side_type: str | int = "ALLY"
    hit_range_id: str = ""
    initial_cnt: int = 1
    profession: str | int = "TOKEN"
    position: str | int = "ALL"
    entity_category: str | int = "DEFAULT"
    occupy_deploy_cnt: bool = True
    exclude_occupied_by_walk_enemy: bool = False
    need_specify_direction: bool = True
    limit_by_host_attack_range: bool | None = None
    card_policy: str | int | None = None
    max_deploy_cnt: int = 1
    max_deck_stack_cnt: int = 0
    base_range: RangeSpec | None = None
    base_range_id: str = ""
    stats: StatsSpec = Field(default_factory=lambda: StatsSpec(**_TOKEN_STATS_DEFAULTS))
    talents: list[TalentSpec] = Field(default_factory=list)
    on_born_buff_keys: list[str] = Field(default_factory=list)
    auras: list[AuraSpec] = Field(default_factory=list)
    projectile_auras: list[ProjectileAuraSpec] = Field(default_factory=list)
    custom_buffs: list[CustomBuffSpec] = Field(default_factory=list)
    custom_ranges: list[dict[str, Any]] = Field(default_factory=list)
    base_attack: AttackProfileSpec | None = None
    skill: SkillSpec | None = None
    script: str | None = None

    model_config = {"extra": "ignore"}

    @model_validator(mode="before")
    @classmethod
    def _merge_default_stats(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        default_is_trap = bool(cls.model_fields["is_trap"].default)
        is_trap = bool(data.get("is_trap", default_is_trap))
        base_defaults = dict(_TRAP_STATS_DEFAULTS if is_trap else _TOKEN_STATS_DEFAULTS)
        raw_stats = data.get("stats")
        if raw_stats is None:
            copied = dict(data)
            copied["stats"] = base_defaults
            return copied
        if isinstance(raw_stats, dict):
            merged = dict(base_defaults)
            if "def_" in raw_stats and "def" not in raw_stats:
                merged.pop("def", None)
            merged.update(raw_stats)
            copied = dict(data)
            copied["stats"] = merged
            return copied
        return data


class TrapSpec(TokenSpec):
    """Operator-owned or stage custom Trap/Mine (`manifest.traps[]`, `is_trap=True`)."""
    is_trap: bool = True
    root_class: Literal["Token", "Trap"] = "Trap"
    profession: str | int = "TRAP"
    position: str | int = "MELEE"
    entity_category: str | int = "TRAP_OR_ITEM"
    occupy_deploy_cnt: bool = False
    exclude_occupied_by_walk_enemy: bool = True
    need_specify_direction: bool = False
    stats: StatsSpec = Field(default_factory=lambda: StatsSpec(**_TRAP_STATS_DEFAULTS))


class AcceptanceCriterion(BaseModel):
    description: str
    metric: str | None = None
    op: Literal["==", "!=", ">", ">=", "<", "<=", "contains"] | None = None
    expected: Any = None


class CustomEffectSpec(BaseModel):
    """Generic runtime-cloned & color-graded Effect variant (isolated from vanilla PoolManager)."""

    effect_key: str = Field(..., min_length=1)
    source_effect_key: str = Field(..., min_length=1)
    desaturate: float = Field(0.0, ge=0.0, le=1.0)
    tint: list[float] = Field(default_factory=lambda: [1.0, 1.0, 1.0, 1.0])
    brightness: float = Field(1.0, ge=0.0)
    grade_textures: bool = True
    sub_effect_overrides: dict[str, str] = Field(default_factory=dict)


class UnitSpec(BaseModel):
    schema_version: str = Field("ark-custom-operator-v1", alias="schema")
    id: str = Field(..., pattern=r"^char_[a-z0-9_]+$")
    name: str
    description: str = ""
    trait_description: str = ""
    rarity: int = Field(6, ge=1, le=6)
    chassis: ChassisSpec = Field(default_factory=ChassisSpec)
    stats: StatsSpec = Field(default_factory=StatsSpec)
    base_range: RangeSpec = Field(default_factory=lambda: RangeSpec(mode="preset", range_id="1-1"))
    token_key: str = Field(
        "",
        description="Maps 1:1 to CharacterData.tokenKey (native operator token key in BattleDataConverter)",
    )
    base_attack: AttackProfileSpec | None = None
    custom_elements: list[CustomElementSpec] = Field(
        default_factory=list,
        description="Declarative custom elemental injuries (#6+, element_id >= 100) registered natively by C++ CustomEpSystem",
    )
    custom_effects: list[CustomEffectSpec] = Field(
        default_factory=list,
        description="Runtime-cloned & color-graded Effect prototypes synthesized natively by C++ CustomInjector",
    )
    custom_buffs: list[CustomBuffSpec] = Field(default_factory=list)
    auras: list[AuraSpec] = Field(default_factory=list, description="Top-level native AuraAbility specs")
    projectile_auras: list[ProjectileAuraSpec] = Field(default_factory=list, description="Top-level native ProjectileAuraAbility specs")
    talents: list[TalentSpec] = Field(default_factory=list)
    skills: list[SkillSpec] = Field(default_factory=list)
    traps: list[TrapSpec] = Field(
        default_factory=list,
        description="Operator-owned custom Traps/Mines (EntityCategory=TRAP_OR_ITEM, 0 deploy slots, host-bound TokenCard)",
    )
    tokens: list[TokenSpec] = Field(
        default_factory=list,
        description="Operator-owned custom Combat Summons/Tokens (EntityCategory=DEFAULT)",
    )
    enemies: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Operator-owned custom movable units / enemies (CustomEnemySpec dicts compiled into manifest.enemies[])",
    )
    script: str | None = Field(None, description="Embedded QuickJS-NG ES2023 script executed natively by C++ ScriptEngine")
    script_file: str | None = Field(None, description="Path to external QuickJS-NG .js file (single source of truth; preferred over inline script)")
    extra_tokens: list[str] = Field(default_factory=list, description="Official Token/Trap prefab keys needed by script for AB closure")
    extra_projectiles: list[str] = Field(default_factory=list, description="Official Projectile prefab keys needed by script for AB closure")
    extra_enemies: list[str] = Field(default_factory=list, description="Official Enemy prefab keys needed by script (e.g. spawnEnemy) for AB closure")
    extra_effects: list[str] = Field(default_factory=list, description="Official Effect prefab keys needed for AB preload closure")
    external_assets: dict[str, str | dict[str, str]] = Field(
        default_factory=dict,
        description="External Unity AssetBundle assets loaded via AssetBundle.LoadFromFile (logical_path -> bundle_path or {bundle_path, asset_name})",
    )
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)

    model_config = {"populate_by_name": True, "extra": "ignore"}


CustomOperatorSpec = UnitSpec


MACRO_PRIMITIVES_DOC: list[dict[str, Any]] = [
    {
        "layer": "L1_buff_action",
        "kind": "evade",
        "compiles_to": "Nodes.Evade",
        "events": ["ON_TAKE_DAMAGE"],
        "params": {"damage_mask": "PHYSICAL|MAGICAL|ALL", "prob_key": "str (default 'prob', 0.0~1.0 in buff blackboard)"},
        "summary": "Roll dodge probability from buff blackboard; cancels incoming damage with CancelReason.MISS and triggers Buff.Event.ON_EVADE_DAMAGE.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "atk_scale_up",
        "compiles_to": "Nodes.AtkScaleUp",
        "events": ["ON_CALCULATE_DAMAGE"],
        "params": {"scale": "float (e.g. 2.0 for 200% pre-DEF attack multiplier)", "scale_key": "str (default 'atk_scale')", "overwrite": "bool (default false)"},
        "summary": "Multiply pre-DEF attack multiplier (atkInfo.atkScale) on ON_CALCULATE_DAMAGE.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "damage_scale",
        "compiles_to": "Nodes.DamageScale",
        "events": ["ON_OUTPUT_DAMAGE", "ON_TAKE_DAMAGE"],
        "params": {"scale_key": "str (default 'damage_scale')", "scale": "float", "damage_mask": "PHYSICAL|MAGICAL|PURE|ELEMENT|ALL", "attack_type_only": "bool", "stackable": "bool"},
        "summary": "Multiply post-DEF outgoing or incoming damage.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "fixed_damage",
        "compiles_to": "Nodes.FixedValueDamage",
        "events": ["ON_BUFF_START", "ON_BUFF_TRIGGER", "ON_TAKE_DAMAGE", "ON_AFTER_OUTPUT_DAMAGE"],
        "params": {"damage_type": "PHYSICAL|MAGICAL|PURE|ELEMENT", "damage": "float", "damage_key": "str", "atk_scale_key": "str", "target": "MODIFIER_TARGET|TARGET|BUFF_OWNER|MODIFIER_SOURCE", "skip_modifier_event": "bool"},
        "summary": "Deal flat or ATK-scaled damage directly via native Nodes.FixedValueDamage.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "atk_damage",
        "compiles_to": "Nodes.AdvancedApplyDamage",
        "events": ["ON_TAKE_DAMAGE", "ON_EVADE_DAMAGE", "ON_AFTER_OUTPUT_DAMAGE", "ON_BUFF_TRIGGER"],
        "params": {"damage_type": "PHYSICAL|MAGICAL|PURE|ELEMENT", "atk_scale": "float", "target": "MODIFIER_TARGET|MODIFIER_SOURCE|TARGET|BUFF_OWNER", "skip_modifier_event": "bool"},
        "summary": "Deal ATK-scaled damage via native Nodes.AdvancedApplyDamage.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "element_damage_by_atk",
        "compiles_to": "Nodes.ApplyElementDamage",
        "events": ["ON_AFTER_OUTPUT_DAMAGE", "ON_ABILITY_CAST_ON_TARGET", "ON_BUFF_TRIGGER"],
        "params": {"element": "SANITY|WATER|FIRE|DARK|ANGER", "atk_scale": "float", "target": "MODIFIER_TARGET|TARGET"},
        "summary": "Inflict elemental injury scaled by owner ATK via native Nodes.ApplyElementDamage.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "element_damage_by_dealt",
        "compiles_to": "Nodes.ApplyElementDamageBasedOnDamageValue",
        "events": ["ON_AFTER_OUTPUT_DAMAGE"],
        "params": {"element": "SANITY|WATER|FIRE|DARK|ANGER", "ratio": "float", "damage_mask": "ALL|PHYSICAL|MAGICAL"},
        "summary": "Inflict elemental injury equal to ratio * actual dealt damage via native Nodes.ApplyElementDamageBasedOnDamageValue.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "convert_damage_if_ep_break",
        "compiles_to": "Nodes.IsTargetInEPBreakRecovery + Nodes.ModifyDamageType",
        "events": ["ON_OUTPUT_DAMAGE", "ON_CALCULATE_DAMAGE"],
        "params": {"element": "SANITY|WATER|FIRE|DARK|ANGER", "new_damage_type": "ELEMENT|PURE|MAGICAL"},
        "summary": "If target is in elemental break recovery of `element`, convert outgoing damage type to `new_damage_type`.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "heal_by_dealt",
        "compiles_to": "Nodes.HealViaDamage",
        "events": ["ON_AFTER_OUTPUT_DAMAGE"],
        "params": {"ratio": "float (written to buff blackboard['heal_scale'])"},
        "summary": "Heal owner by ratio * dealt damage via native Nodes.HealViaDamage (HealType.DAMAGE_SCALE).",
    },
    {
        "layer": "L1_buff_action",
        "kind": "apply_buff",
        "compiles_to": "Nodes.CreateBuffById",
        "events": ["ANY"],
        "params": {
            "buff_key": "str (exact official BuffDB key or custom_buffs[].key -> _buffKey)",
            "target": "BUFF_OWNER|TARGET|MODIFIER_TARGET|MODIFIER_SOURCE (-> _buffOwner)",
            "is_derived": "bool (-> _isDerivedBuff)",
            "load_from_blackboard": "bool (-> _loadFromBlackboard)",
            "finish_with_parent": "bool (-> _finishDerivedBuffIfParentFinish)",
        },
        "summary": "Direct 1:1 shorthand for official Nodes.CreateBuffById (zero magic routing; unknown fields are rejected).",
    },
    {
        "layer": "L1_buff_action",
        "kind": "remove_buff",
        "compiles_to": "Nodes.FinishBuffsById",
        "events": ["ANY"],
        "params": {"buff_key": "str", "target": "BUFF_OWNER|TARGET", "dec_stack": "bool"},
        "summary": "Remove or decrement stacks of a buff by key via native Nodes.FinishBuffsById.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "modify_sp",
        "compiles_to": "Nodes.ModifySp",
        "events": ["ANY"],
        "params": {"value": "int", "target": "BUFF_OWNER|TARGET"},
        "summary": "Add or subtract integer SP via native Nodes.ModifySp.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "filter_damage_type",
        "compiles_to": "Nodes.FilterDamageModifer",
        "events": ["ON_TAKE_DAMAGE", "ON_OUTPUT_DAMAGE", "ON_AFTER_OUTPUT_DAMAGE"],
        "params": {"damage_mask": "PHYSICAL|MAGICAL|PURE|ELEMENT|ALL", "attack_type": "NORMAL|SKILL|null"},
        "summary": "Short-circuit action array unless current modifier matches damage/attack type.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "always_next",
        "compiles_to": "Nodes.AlwaysNext",
        "events": ["ANY"],
        "params": {},
        "summary": "Native flow control node Nodes.AlwaysNext.",
    },
    {
        "layer": "L1_buff_action",
        "kind": "if_not",
        "compiles_to": "Nodes.IfNot",
        "events": ["ANY"],
        "params": {},
        "summary": "Native flow control negation node Nodes.IfNot.",
    },
    {
        "layer": "L2a_raw_node",
        "kind": "raw_node",
        "compiles_to": "Any of 1,691 Torappu.Battle.Action.Nodes.*",
        "events": ["ANY"],
        "params": {
            "node_type": "str (exact C# class name)",
            "fields": "dict of exact serialized fields (supports bool, int, float, FP, string, string[], int[]/Enum[], BuffData, BuffData[], TargetOptions)",
        },
        "summary": "Schema-validated direct instantiation of all 1,691 official Arknights 2.8.01 ActionNodes.",
    },
]
