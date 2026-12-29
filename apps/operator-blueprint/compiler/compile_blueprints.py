#!/usr/bin/env python3
"""Operator Blueprint Compiler for Arknights.

Compiles read-only client JSON tables, `buff_template_data` BSON, and Unity
AssetBundle prefabs (charpack, [uc]skills, [uc]equips, [uc]projectiles,
[uc]dynamicabilities, pkgrps/btl_pfb_tokens) into standardized blueprint JSON
files conforming strictly to `apps/operator-blueprint/SCHEMA.md`.

Usage:
    PYTHONPATH=<path-to-Ark-Unpacker> \
    ark-battle/.venv/bin/python \
        apps/operator-blueprint/compiler/compile_blueprints.py \
        [--chars char_002_amiya ...] [--all]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

import UnityPy
from UnityPy.enums.BundleFile import CompressionFlags
from UnityPy.helpers import CompressionHelper

try:
    from src.lz4ak.Block import decompress_lz4ak

    CompressionHelper.DECOMPRESSION_MAP[CompressionFlags.LZHAM] = decompress_lz4ak
except ImportError:
    _ark_src = Path(__file__).resolve().parents[3] / "ark-battle" / "src"
    if _ark_src.is_dir() and str(_ark_src) not in sys.path:
        sys.path.insert(0, str(_ark_src))
    from arkstudio.core.runtime_paths import CODEC_SOURCE, PYTHON_TOOLS
    from arkstudio.materials.formats.unity_reader import configure_reader

    configure_reader(PYTHON_TOOLS, CODEC_SOURCE)


# =============================================================================
# Paths & Constants
# =============================================================================

REPO_ROOT = Path(__file__).resolve().parents[3]
APP_ROOT = REPO_ROOT / "apps/operator-blueprint"
OUT_DATA_DIR = APP_ROOT / "public/data"
OUT_OPS_DIR = OUT_DATA_DIR / "operators"


def _env_path(key: str, fallback: Path) -> Path:
    val = os.environ.get(key, "").strip()
    return Path(val).expanduser().resolve() if val else fallback


def _resolve_ab_win() -> Path:
    if os.environ.get("ARKSTUDIO_AB_ROOT", "").strip():
        return Path(os.environ["ARKSTUDIO_AB_ROOT"]).expanduser().resolve()
    for key in ("ARKSTUDIO_CLIENT_DIR", "ARKSTUDIO_PC_CLIENT", "ARK_CLIENT_DIR"):
        if os.environ.get(key, "").strip():
            return (
                Path(os.environ[key]).expanduser().resolve()
                / "Arknights_Data/StreamingAssets/AB/Windows"
            )
    _ark_src = REPO_ROOT / "ark-battle" / "src"
    if _ark_src.is_dir():
        if str(_ark_src) not in sys.path:
            sys.path.insert(0, str(_ark_src))
        try:
            from arkstudio.core.runtime_paths import resolve_client_ab_root

            found = resolve_client_ab_root(platform="Windows")
            if found is not None:
                return found
        except Exception:
            pass
    return REPO_ROOT / "game/Arknights/Arknights_Data/StreamingAssets/AB/Windows"


CLIENT_DATA_MECHANICS = _env_path(
    "ARKSTUDIO_CLIENT_DATA_DIR", REPO_ROOT / "docs/mechanics/assets/client_data"
)
CLIENT_DATA_HOTUPDATE = _env_path(
    "ARKSTUDIO_HOTUPDATE_DATA_DIR", REPO_ROOT / "analysis/hotupdate/current/client_data"
)
BUFF_BSON_PATH = _env_path(
    "ARKSTUDIO_BUFF_BSON", REPO_ROOT / "docs/mechanics/assets/client_anon/buff_template_data"
)
ACTION_CATALOG_PATH = REPO_ROOT / "docs/mechanics/public/data/action-nodes-catalog.json"

AB_WIN = _resolve_ab_win()
MONOSCRIPT_BIN = AB_WIN / "anon/76d3c22213155a6eeaed6d0e36b96036.bin"
CHARPACK_DIR = AB_WIN / "charpack"
PREFABS_DIR = AB_WIN / "battle/prefabs"
PKGRPS_DIR = AB_WIN / "pkgrps"

PHASE1_CHARS = [
    "char_002_amiya",
    "char_1013_chen2",
    "char_003_kalts",
    "char_1045_svash2",
    "char_1035_wisdel",
    "char_4133_logos",
    "char_4152_morphs",
    "char_2027_wang",
    "char_4212_nasti",
    "char_4072_ironmn",
    "char_4123_ela",
]

MAX_BUFF_DEPTH = 4
MAX_ACTION_NODES_PER_BUFF = 120
MAX_ABILITY_DEPTH = 10


# =============================================================================
# Enum Tables (verified from dump.cs)
# =============================================================================

PROFESSION_MAP: dict[int, str] = {
    0: "NONE",
    1: "WARRIOR",
    2: "SNIPER",
    4: "TANK",
    8: "MEDIC",
    16: "SUPPORT",
    32: "CASTER",
    64: "SPECIAL",
    128: "TOKEN",
    256: "TRAP",
    512: "PIONEER",
}

SP_TYPE_LABEL: dict[int, str] = {
    0: "无",
    1: "自动回复",
    2: "攻击回复",
    4: "受击回复",
    6: "攻受回复",
    7: "全方式回复",
    8: "被动",
}

SKILL_TYPE_LABEL: dict[int, str] = {
    0: "被动触发",
    1: "手动触发",
    2: "自动触发",
}

DAMAGE_TYPE_LABEL: dict[int, str] = {
    0: "无",
    1: "物理",
    2: "法术",
    3: "真实",
    4: "治疗",
    5: "元素",
}

ATTRIBUTE_TYPE_MAP: dict[int, tuple[str, str]] = {
    # enum_val: (display_name, default_bb_key)
    0: ("MAX_HP", "max_hp"),
    1: ("ATK", "atk"),
    2: ("DEF", "def"),
    3: ("法术抗性", "magic_resistance"),
    4: ("部署费用", "cost"),
    5: ("阻挡数", "block_cnt"),
    6: ("移速", "move_speed"),
    7: ("攻速", "attack_speed"),
    8: ("攻击间隔", "base_attack_time"),
    13: ("每秒回血", "hp_recovery_per_sec"),
    14: ("每秒回技力", "sp_recovery_per_sec"),
    15: ("射程前伸", "ability_range_forward_extend"),
    16: ("最大部署数", "max_deploy_count"),
    17: ("无视防御比例", "def_penetrate"),
    18: ("无视法抗比例", "magic_resist_penetrate"),
    19: ("每秒按上限回血", "hp_recovery_per_sec_by_max_hp_ratio"),
    20: ("嘲讽等级", "taunt_level"),
    21: ("再部署时间", "respawn_time"),
    22: ("最大堆叠数", "max_deck_stack_cnt"),
    23: ("重量等级", "mass_level"),
    24: ("推拉力道", "base_force_level"),
    25: ("无视防御固定", "def_penetrate_fixed"),
    26: ("抵抗系数", "one_minus_status_resistance"),
    27: ("无视法抗固定", "magic_resist_penetrate_fixed"),
    28: ("元素上限", "max_ep"),
    29: ("元素自然恢复", "ep_recovery_per_sec"),
    30: ("技力回复效率", "sp_recover_ratio"),
    31: ("元素损伤减免", "ep_damage_resistance"),
    32: ("元素抗性", "ep_resistance"),
    33: ("物理命中率", "damage_hitrate_physical"),
    34: ("法术命中率", "damage_hitrate_magical"),
    35: ("损伤爆发恢复速", "ep_break_recover_speed"),
    36: ("停顿/减速", "slow_down"),
    37: ("阻挡半径缩放", "block_radius_scale"),
}

FORMULA_ITEM_MAP: dict[int, str] = {
    0: "ADDITION",
    1: "MULTIPLIER",
    2: "FINAL_ADDITION",
    3: "FINAL_SCALER",
}

OVERRIDE_TYPE_MAP: dict[int, str] = {
    0: "DEFAULT",
    1: "STACK",
    2: "UNIQUE",
    3: "EXTEND",
    4: "EXTEND_TIME",
}

ABNORMAL_FLAG_MAP: dict[int, str] = {
    0: "晕眩 (STUNNED)",
    1: "停回技力 (SP_RECOVER_STOPPED)",
    2: "不可选中 (TARGET_FREE)",
    3: "不可阻挡 (BLOCK_FREE)",
    4: "隐藏 (HIDDEN)",
    5: "无敌 (INVINCIBLE)",
    6: "锁血 (UNDEADABLE)",
    7: "不可治疗 (HEAL_FREE)",
    8: "失衡免疫 (UNBALANCE_IMMUNE)",
    9: "隐匿 (INVISIBLE)",
    11: "缴械 (DISARMED)",
    12: "沉默 (SILENCED)",
    13: "束缚 (UNMOVABLE)",
    15: "友方不可选 (ALLY_TARGET_FREE)",
    16: "冻结 (FROZEN)",
    17: "迷彩 (CAMOUFLAGE)",
    18: "强制缴械 (FORCE_DISARMED)",
    19: "无易伤晕眩 (STUNNED_NO_AMPLIFY)",
    20: "禁用普攻 (DISABLE_COMBAT)",
    21: "免疫元素损伤 (ELEMENT_FREE_ALL)",
    22: "私有束缚 (UNMOVABLE_PRIVATE)",
    23: "寒冷 (COLD)",
    24: "禁止开技 (SKILL_NOT_ACTIVATABLE)",
    25: "浮空 (LEVITATE)",
    26: "战栗/囚禁 (DURANCE)",
    27: "不可撤退 (NOT_WITHDRAWABLE)",
    28: "离地 (OUT_OF_GROUND)",
    29: "禁改技力 (SP_MODIFY_STOPPED)",
    30: "无视抵抗 (ANTI_STATUS_RESISTABLE)",
    31: "普攻缴械 (DISARMED_COMBAT)",
    32: "高台不可选 (TOWER_TARGET_FREE)",
    33: "恐惧 (FEARED)",
    34: "异常态可开技 (SKILL_ACTIVABLE_IN_ABNORMAL)",
    35: "移动态不可选 (MOTION_TARGET_FREE)",
    36: "强制浮空 (FORCE_LEVITATE)",
    39: "麻痹 (PALSY)",
    40: "麻痹中 (PALSYING)",
    41: "吸引 (ATTRACTED)",
    42: "私有恐惧 (FEARED_PRIVATE)",
    43: "沉睡 (DOZE)",
    44: "传送态 (TELEPORTED)",
    45: "失重/束地 (GROUND_BOUND)",
}

ABILITY_EVENT_LABELS: dict[int, str] = {
    0: "OnAttach",
    1: "OnDetach",
    2: "OnCastStart",
    3: "OnCastEnd",
    4: "OnSpellOn",
    5: "OnSpellEnd",
    6: "OnAttackFinish",
    7: "OnAttackCheckPoint",
    8: "OnOverload",
}

BUFF_EVENT_LABELS: dict[str, str] = {
    "ON_BUFF_START": "Buff 挂载 (ON_BUFF_START)",
    "ON_BUFF_FINISH": "Buff 结束 (ON_BUFF_FINISH)",
    "ON_BUFF_TRIGGER": "外部触发 (ON_BUFF_TRIGGER)",
    "ON_BUFF_ENABLE": "Buff 启用 (ON_BUFF_ENABLE)",
    "ON_BUFF_DISABLE": "Buff 禁用 (ON_BUFF_DISABLE)",
    "ON_OWNER_BORN": "宿主落地 (ON_OWNER_BORN)",
    "ON_OWNER_DEAD": "宿主退场/死亡 (ON_OWNER_DEAD)",
    "ON_OWNER_EXIT": "宿主离场 (ON_OWNER_EXIT)",
    "ON_OWNER_WITHDRAW": "宿主撤退 (ON_OWNER_WITHDRAW)",
    "ON_ATTACK_START": "普攻前摇开始 (ON_ATTACK_START)",
    "ON_ATTACK_FINISH": "普攻结束 (ON_ATTACK_FINISH)",
    "ON_ATTACK_HIT": "攻击命中 (ON_ATTACK_HIT)",
    "ON_ABILITY_START": "能力施放开始 (ON_ABILITY_START)",
    "ON_ABILITY_END": "能力施放结束 (ON_ABILITY_END)",
    "ON_DAMAGE": "造成伤害时 (ON_DAMAGE)",
    "ON_BE_DAMAGED": "受到伤害时 (ON_BE_DAMAGED)",
    "ON_BEFORE_DAMAGE": "伤害结算前 (ON_BEFORE_DAMAGE)",
    "ON_AFTER_DAMAGE": "伤害结算后 (ON_AFTER_DAMAGE)",
    "ON_HEAL": "造成治疗时 (ON_HEAL)",
    "ON_BE_HEALED": "受到治疗时 (ON_BE_HEALED)",
    "ON_ELEMENT_DAMAGE": "造成元素损伤时 (ON_ELEMENT_DAMAGE)",
    "ON_BE_ELEMENT_DAMAGED": "受到元素损伤时 (ON_BE_ELEMENT_DAMAGED)",
    "ON_KILL_ENEMY": "击杀敌人时 (ON_KILL_ENEMY)",
    "ON_SKILL_START": "技能开启时 (ON_SKILL_START)",
    "ON_SKILL_END": "技能结束时 (ON_SKILL_END)",
    "ON_TICK": "每帧/周期触发 (ON_TICK)",
    "ON_INTERVAL": "定时间隔触发 (ON_INTERVAL)",
    "ON_TRY_SET_HP_ZERO": "濒死归零拦截 (ON_TRY_SET_HP_ZERO)",
    "ON_HIT_OBJECT": "弹道命中目标 (ON_HIT_OBJECT)",
    "ON_PROJECTILE_REACH": "弹道抵达落点 (ON_PROJECTILE_REACH)",
    "ON_PROJECTILE_STOP": "弹道停止销毁 (ON_PROJECTILE_STOP)",
    "ON_MODIFIER_APPLY": "修饰器结算时 (ON_MODIFIER_APPLY)",
    "ON_STACK_CNT_CHANGE": "层数变化时 (ON_STACK_CNT_CHANGE)",
    "ON_BLOCK_CHANGE": "阻挡变化时 (ON_BLOCK_CHANGE)",
    "ON_MODE_SWITCH": "切换形态时 (ON_MODE_SWITCH)",
    "ON_CARD_DEPLOY": "手牌部署时 (ON_CARD_DEPLOY)",
}

TARGET_SIDE_MAP: dict[int, str] = {
    0: "无",
    1: "我方",
    2: "敌方",
    3: "全阵营",
    4: "中立",
}

TARGET_MOTION_MAP: dict[int, str] = {
    0: "无",
    1: "地面",
    2: "飞行",
    3: "地面+飞行",
}


# =============================================================================
# Semi-Structured Chinese + English Mechanical Naming Table
# =============================================================================

CLASS_LABELS: dict[str, str] = {
    # Character & Modes
    "Character": "干员实体",
    "UnitMode": "形态模式",
    # Abilities - Attacks & Heals
    "MeleeAttack": "近战普攻",
    "MultiMeleeAttack": "近战连击普攻",
    "RangedAttack": "远程弹道普攻",
    "MultiRangedAttack": "远程连发普攻",
    "MultiRangedAttackWithResetSpellCnt": "远程连发普攻（重置计次）",
    "DuoRangedAttack": "双弹道远程普攻",
    "RangedHeal": "远程治疗",
    "MeleeHeal": "近战治疗",
    "AOEAttack": "范围攻击",
    # Abilities - Buffs & Auras
    "ActiveBuffAbility": "主动 Buff",
    "PassiveBuffAbility": "被动 Buff",
    "AuraAbility": "范围光环",
    "GlobalAuraAbility": "全图光环",
    "ProjectileAuraAbility": "弹道光环",
    "ToggleablePassiveBuffAbility": "条件开关被动",
    "ToggleablePassiveAbilityGroup": "条件开关能力组",
    "ActiveAbilityWrapper": "限时挂载包装器",
    "EmptyAbility": "空能力占位",
    "EmptyAnimatedAbility": "空动画能力",
    # Abilities - Composite Groups
    "AbilityParallelGroup": "并行能力组",
    "AbilitySequenceGroup": "顺序能力组",
    "AbilityFirstSucceedGroup": "优先级择一能力组",
    "AbilitySelectableGroup": "条件选择能力组",
    "AbilityRandomGroup": "随机能力组",
    # Abilities - Action & Summon
    "AnimatedActionToTargetAbility": "对目标动作能力",
    "AnimatedActionToOwnerAbility": "对自身动作能力",
    "ActionAbility": "动作执行能力",
    "SpawnTokenOnTileByIDAbility": "地块召唤召唤物",
    "BslimeTalent_1": "弹道拦截/触发天赋能力",
    # AbilityStandard.Behaviours
    "AbilityEventCounter": "弹匣/计次器",
    "BuffAfterAffecting": "结束后挂 Buff",
    "BuffDuringSkill": "技能期间挂 Buff",
    "BuffDuringCastingFixed": "施放期间挂 Buff",
    "BuffToOwner": "向宿主挂 Buff",
    "BuffToOwnerDuringAbility": "能力期间向宿主挂 Buff",
    "BuffToCastTargets": "向施放目标挂 Buff",
    "ExtraAbilities": "附加联动能力",
    "ProjectileMoveScaleBehaviour": "弹道移速缩放",
    "Svash2DeckAuraBehaviour": "待部署手牌光环",
    "ChantBeforeSkill": "技能前吟唱",
    "AutoInterruptBehaviour": "自动打断控制",
    # Skills
    "BasicSkill": "基础技能",
    "CastSkill": "主动施放技能",
    "CastSkillWithLimitTimes": "弹药/限次技能",
    "CastSkillWithSuspendable": "可手动关闭技能",
    "ReplacementSkill": "普攻替换强力击",
    "ReplacementSkillFixed": "强力击替换技能",
    "AutoTriggerSkill": "自动触发技能",
    "PassiveSkill": "被动常驻技能",
    "ToggleSkill": "开关切换技能",
    "OverloadSkill": "过载技能",
    # Talents & Checkers
    "Talent": "天赋挂载器",
    "DeckBuffTalent": "编队/手牌天赋",
    "AppearTalent": "登场触发天赋",
    "ProbAdditionNextAtkTalent": "概率强化下次攻击天赋",
    "MapTagToggleChecker": "地图标签开关校验",
    "GameTagToggleChecker": "玩法模式开关校验",
    "HpRatioToggleChecker": "生命比例开关校验",
    "BuffToggleChecker": "Buff 持有开关校验",
    # Selectors, Validators & Ranges
    "SelectorTrigger": "索敌触发器",
    "AdvancedSelector": "高级目标选择器",
    "SelfSelector": "自身选择器",
    "RandomSelector": "随机目标选择器",
    "TileSelector": "地块选择器",
    "ParallelGroupSelector": "并行组合选择器",
    "TokenOrAdvancedSelector": "召唤物优先选择器",
    "AdvancedSelectorTokenOrHost": "宿主/召唤物选择器",
    "BlockedOrAdvancedSelector": "阻挡优先选择器",
    "AllyBlockedAdvancedSelector": "友方阻挡选择器",
    "SecondaryFilterAdvancedSelector": "二次过滤选择器",
    "NecromancerQueueTileSelector": "死灵队列地块选择器",
    "NecromancerUpgradeTokenSelector": "召唤物升级选择器",
    "AdvancedProjectileSelector": "弹道目标选择器",
    "TargetValidator": "目标校验器",
    "TokenOrHostTargetValidator": "宿主/召唤物校验器",
    "FilterGroupTagTargetValidator": "分组标签校验器",
    "FilterBuffTargetValidator": "Buff 过滤校验器",
    "ProjectileValidator": "弹道校验器",
    "AutoLoadBoxRange": "标准攻击范围网格",
    "GlobalRange": "全图范围",
    "EmptyRange": "无范围",
    "CircleRange": "圆形半径范围",
    "FixedBoxRange": "固定矩形范围",
    # Projectiles
    "SimpleProjectile": "标准弹道",
    "AttachToTarget": "附着目标运动",
    "LinearMovement": "直线弹道运动",
    "ParabolaMovement": "抛物线弹道运动",
    "BezierMovement": "贝塞尔曲线运动",
    "FollowTargetMovement": "追踪目标运动",
    "TrackMovement": "锁定追踪运动",
    "SelectorForceHitBehaviour": "范围强制命中判定",
    "SelectorHitBehaviour": "范围命中判定",
    "SimpleHitBehaviour": "单体命中判定",
    "RadiusHitBehaviour": "圆形溅射命中判定",
    "BoxHitBehaviour": "矩形命中判定",
    "PiercingHitBehaviour": "穿透命中判定",
    "MultiHitBehaviour": "多段命中判定",
    # Presentation / Visual
    "UberEffectEmitter": "特效发射器",
    "MultiHitUberEffectEmitter": "多段受击特效发射器",
    "MultiChargeUberEffectEmitter": "多段充能特效发射器",
    "UberAnimationEffectEmitter": "动画特效发射器",
    "FunnelEffectEmitter": "浮游单元特效发射器",
    "MuzzleGroupEffectEmitter": "多枪口特效发射器",
    "ThreePartOneshotAnimation": "三段式单次动画",
    "ThreePartChannelingAnimation": "三段式引导动画",
    "AnimationEmitBehaviour": "动画触发器",
    "EffectBehaviour": "弹道特效表现",
    "HarpoonRenderer": "链索渲染器",
    "ChainLightningEffectBehaviour": "闪电链特效表现",
    "SequenceEffectBehaviour": "序列特效表现",
    "ShadowController": "阴影控制器",
    "SimpleUnitAnimatorHooker": "动作动画替换器",
    "ReadySkillEffect": "技能就绪特效",
    "UnitDataFlowConfig": "表现数据流配置",
    "CommonUICardPluginTalent": "待部署卡面 UI 插件",
    "CardIconWithNumPluginTalent": "卡面计数角标 UI 插件",
    "Svash2Skchr3CardIconPluginTalent": "凛御银灰卡面角标 UI 插件",
}

PRESENTATION_CLASSES: set[str] = {
    "UberEffectEmitter",
    "MultiHitUberEffectEmitter",
    "MultiChargeUberEffectEmitter",
    "UberAnimationEffectEmitter",
    "FunnelEffectEmitter",
    "MuzzleGroupEffectEmitter",
    "ThreePartOneshotAnimation",
    "ThreePartChannelingAnimation",
    "AnimationEmitBehaviour",
    "EffectBehaviour",
    "HarpoonRenderer",
    "ChainLightningEffectBehaviour",
    "SequenceEffectBehaviour",
    "ShadowController",
    "SimpleUnitAnimatorHooker",
    "ReadySkillEffect",
    "UnitDataFlowConfig",
    "CommonUICardPluginTalent",
    "CardIconWithNumPluginTalent",
    "Svash2Skchr3CardIconPluginTalent",
}

PRESENTATION_ACTION_NODES: set[str] = {
    "PlayAudio",
    "PlayEffect",
    "CreateEffect",
    "CreateEffectHookProjectileEffect",
    "PlayAnimation",
    "PlayUnitAnimation",
    "CameraShake",
    "LogExtraBattleInfo",
    "ChangeAnimatorMeshRenderer",
    "ModifyAnimatorHookerReplacePair",
    "ShowRoutePreviewCursor",
    "SandboxShowToast",
    "DebugNode",
    "LogEventFunLiveModeOnly",
}

COMPOSITE_ABILITY_CLASSES: set[str] = {
    "AbilityParallelGroup",
    "AbilitySequenceGroup",
    "AbilityFirstSucceedGroup",
    "AbilitySelectableGroup",
    "AbilityRandomGroup",
    "ActiveAbilityWrapper",
    "ToggleablePassiveAbilityGroup",
}

SELECTOR_CLASSES: set[str] = {
    "SelectorTrigger",
    "AdvancedSelector",
    "SelfSelector",
    "RandomSelector",
    "TileSelector",
    "ParallelGroupSelector",
    "TokenOrAdvancedSelector",
    "AdvancedSelectorTokenOrHost",
    "BlockedOrAdvancedSelector",
    "AllyBlockedAdvancedSelector",
    "SecondaryFilterAdvancedSelector",
    "NecromancerQueueTileSelector",
    "NecromancerUpgradeTokenSelector",
    "AdvancedProjectileSelector",
    "TargetValidator",
    "TokenOrHostTargetValidator",
    "FilterGroupTagTargetValidator",
    "FilterBuffTargetValidator",
    "ProjectileValidator",
    "AutoLoadBoxRange",
    "GlobalRange",
    "EmptyRange",
    "CircleRange",
    "FixedBoxRange",
    "MapTagToggleChecker",
    "GameTagToggleChecker",
    "HpRatioToggleChecker",
    "BuffToggleChecker",
}

SKILL_CLASSES: set[str] = {
    "BasicSkill",
    "CastSkill",
    "CastSkillWithLimitTimes",
    "CastSkillWithSuspendable",
    "ReplacementSkill",
    "ReplacementSkillFixed",
    "AutoTriggerSkill",
    "PassiveSkill",
    "ToggleSkill",
    "OverloadSkill",
}

TALENT_CLASSES: set[str] = {
    "Talent",
    "DeckBuffTalent",
    "AppearTalent",
    "ProbAdditionNextAtkTalent",
}

ABILITY_BEHAVIOUR_CLASSES: set[str] = {
    "AbilityEventCounter",
    "BuffAfterAffecting",
    "BuffDuringSkill",
    "BuffDuringCastingFixed",
    "BuffToOwner",
    "BuffToOwnerDuringAbility",
    "BuffToCastTargets",
    "ExtraAbilities",
    "ProjectileMoveScaleBehaviour",
    "Svash2DeckAuraBehaviour",
    "ChantBeforeSkill",
    "AutoInterruptBehaviour",
}


def is_presentation_component(class_name: str) -> bool:
    if class_name in PRESENTATION_CLASSES:
        return True
    low = class_name.lower()
    return any(
        k in low
        for k in (
            "effectemitter",
            "effectbehaviour",
            "animatorhooker",
            "renderer",
            "shadowcontroller",
            "uicardplugin",
            "iconplugin",
            "threepart",
            "readyskilleffect",
            "dataflowconfig",
        )
    )


def is_presentation_action(action_name: str, catalog_cat: str | None = None) -> bool:
    if action_name == "EmitProjectile":
        return False
    if action_name in PRESENTATION_ACTION_NODES:
        return True
    if catalog_cat == "visual" and "projectile" not in action_name.lower():
        return True
    low = action_name.lower()
    return any(k in low for k in ("playaudio", "createeffect", "playeffect", "playanimation", "playunitanimation", "camerashake"))


def label_for_class(class_name: str) -> str:
    if class_name in CLASS_LABELS:
        return CLASS_LABELS[class_name]
    if class_name.endswith("Selector"):
        return f"选择器 ({class_name})"
    if class_name.endswith("Validator"):
        return f"校验器 ({class_name})"
    if class_name.endswith("Range"):
        return f"范围 ({class_name})"
    if class_name.endswith("ToggleChecker"):
        return f"开关校验 ({class_name})"
    if class_name.endswith("Movement"):
        return f"弹道运动 ({class_name})"
    if class_name.endswith("HitBehaviour"):
        return f"弹道命中 ({class_name})"
    if class_name.endswith("Skill"):
        return f"技能组件 ({class_name})"
    if class_name.endswith("Talent"):
        return f"天赋组件 ({class_name})"
    if class_name.endswith("Ability"):
        return f"能力 ({class_name})"
    if class_name.endswith("Behaviour"):
        return f"行为挂载 ({class_name})"
    return class_name


def wiki_path_for(kind: str, class_name: str = "") -> str | None:
    if kind == "buff":
        return "/status/buff-system.html"
    if kind == "projectile":
        return "/targeting/projectiles.html"
    if kind == "selector":
        if "Range" in class_name:
            return "/targeting/range-and-vision.html"
        return "/targeting/target-selection.html"
    if kind == "action":
        return "/status/action-nodes-catalog.html"
    if kind == "ability":
        return "/unit/ability-components.html"
    if class_name in SKILL_CLASSES or class_name.endswith("Skill"):
        return "/unit/skill/lifecycle-and-subclasses.html"
    if class_name in TALENT_CLASSES or "Talent" in class_name:
        return "/unit/talents-and-equips.html"
    if class_name in ("Character", "UnitMode"):
        return "/unit/entity-and-states.html"
    return None


def strip_rich_tags(text: str | None) -> str:
    if not text:
        return ""
    s = re.sub(r"<@[^>]+>", "", text)
    s = re.sub(r"<\$[^>]+>", "", s)
    s = s.replace("</>", "")
    return s.strip()


def clean_raw(obj: Any, depth: int = 0) -> Any:
    """Prune bulky Unity / BSON structures while keeping inspectable metadata."""
    if depth > 4:
        return "..."
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("m_Script", "m_GameObject", "m_Enabled", "SerializedObjectReferences"):
                continue
            if isinstance(v, dict) and set(v.keys()) == {"m_FileID", "m_PathID"}:
                if v.get("m_PathID", 0) == 0:
                    continue
                out[k] = f"PPtr({v['m_PathID']})"
                continue
            if k == "SerializedState" and isinstance(v, str) and len(v) > 240:
                out[k] = v[:240] + "..."
                continue
            if isinstance(v, list) and len(v) > 12:
                out[k] = [clean_raw(x, depth + 1) for x in v[:8]] + [f"...(+{len(v) - 8})"]
                continue
            out[k] = clean_raw(v, depth + 1)
        return out
    if isinstance(obj, list):
        if len(obj) > 12:
            return [clean_raw(x, depth + 1) for x in obj[:8]] + [f"...(+{len(obj) - 8})"]
        return [clean_raw(x, depth + 1) for x in obj]
    if isinstance(obj, float):
        return round(obj, 4)
    return obj


# =============================================================================
# Pure-Python BSON Decoder & Lazy Index for buff_template_data
# =============================================================================

def _decode_bson_doc(buf: bytes, start: int) -> tuple[dict[str, Any], int]:
    dlen = struct.unpack_from("<i", buf, start)[0]
    end = start + dlen
    pos = start + 4
    out: dict[str, Any] = {}
    while pos < end - 1:
        etype = buf[pos]
        pos += 1
        if etype == 0:
            break
        nul = buf.index(0, pos)
        key = buf[pos:nul].decode("utf-8", errors="replace")
        pos = nul + 1
        if etype == 0x01:
            val = struct.unpack_from("<d", buf, pos)[0]
            pos += 8
        elif etype == 0x02:
            slen = struct.unpack_from("<i", buf, pos)[0]
            val = buf[pos + 4 : pos + 4 + slen - 1].decode("utf-8", errors="replace")
            pos += 4 + slen
        elif etype == 0x03:
            val, pos = _decode_bson_doc(buf, pos)
        elif etype == 0x04:
            ad, pos = _decode_bson_doc(buf, pos)
            if all(str(i) in ad for i in range(len(ad))):
                val = [ad[str(i)] for i in range(len(ad))]
            else:
                val = list(ad.values())
        elif etype == 0x05:
            blen = struct.unpack_from("<i", buf, pos)[0]
            val = f"<binary:{blen}>"
            pos += 5 + blen
        elif etype in (0x06, 0x0A, 0x7F, 0xFF):
            val = None
        elif etype == 0x07:
            val = buf[pos : pos + 12].hex()
            pos += 12
        elif etype == 0x08:
            val = bool(buf[pos])
            pos += 1
        elif etype in (0x09, 0x11, 0x12):
            val = struct.unpack_from("<q", buf, pos)[0]
            pos += 8
        elif etype == 0x0B:
            n1 = buf.index(0, pos)
            n2 = buf.index(0, n1 + 1)
            val = buf[pos:n1].decode("utf-8", errors="replace")
            pos = n2 + 1
        elif etype == 0x10:
            val = struct.unpack_from("<i", buf, pos)[0]
            pos += 4
        else:
            raise ValueError(f"Unsupported BSON type {etype:#x} at {pos - 1}")
        out[key] = val
    return out, end


class BuffBsonIndex:
    def __init__(self, path: Path):
        self.raw = path.read_bytes()
        self.offsets: dict[str, tuple[int, int]] = {}
        self._cache: dict[str, dict[str, Any]] = {}
        pos = 4
        end = len(self.raw) - 1
        while pos < end:
            etype = self.raw[pos]
            pos += 1
            if etype == 0:
                break
            nul = self.raw.index(0, pos)
            tkey = self.raw[pos:nul].decode("utf-8", errors="replace")
            pos = nul + 1
            dlen = struct.unpack_from("<i", self.raw, pos)[0]
            self.offsets[tkey] = (pos, dlen)
            pos += dlen

    def get(self, template_key: str) -> dict[str, Any] | None:
        if not template_key:
            return None
        if template_key in self._cache:
            return self._cache[template_key]
        loc = self.offsets.get(template_key)
        if not loc:
            return None
        doc, _ = _decode_bson_doc(self.raw, loc[0])
        self._cache[template_key] = doc
        return doc


# =============================================================================
# Unity AssetBundle Prefab Tree Representation
# =============================================================================

class ComponentInfo:
    __slots__ = ("path_id", "go_path_id", "class_name", "fields")

    def __init__(self, path_id: int, go_path_id: int, class_name: str, fields: dict[str, Any]):
        self.path_id = path_id
        self.go_path_id = go_path_id
        self.class_name = class_name
        self.fields = fields


class GameObjectNode:
    __slots__ = ("path_id", "name", "active", "components", "children")

    def __init__(self, path_id: int, name: str, active: bool):
        self.path_id = path_id
        self.name = name
        self.active = active
        self.components: list[ComponentInfo] = []
        self.children: list[GameObjectNode] = []

    def find_child(self, name: str) -> GameObjectNode | None:
        for ch in self.children:
            if ch.name == name:
                return ch
        return None

    def find_descendant(self, name: str) -> GameObjectNode | None:
        for ch in self.children:
            if ch.name == name:
                return ch
            found = ch.find_descendant(name)
            if found is not None:
                return found
        return None

    def find_all_descendants(self, name: str, skip_names: set[str] | None = None) -> list[GameObjectNode]:
        out: list[GameObjectNode] = []
        for ch in self.children:
            if skip_names and ch.name in skip_names:
                continue
            if ch.name == name:
                out.append(ch)
            out.extend(ch.find_all_descendants(name, skip_names=skip_names))
        return out


class ParsedBundle:
    """Parsed view over a Unity AssetBundle with fast GameObject & Component lookup."""

    def __init__(self, ab_path: Path, script_map: dict[int, str]):
        self.ab_path = ab_path
        self.env = UnityPy.load(str(ab_path))
        self.script_map = script_map
        self.by_pid: dict[int, Any] = {o.path_id: o for o in self.env.objects}
        self._tf_map: dict[int, dict[str, Any]] | None = None
        self._go_to_tf: dict[int, dict[str, Any]] | None = None
        self._comp_cache: dict[int, ComponentInfo | None] = {}
        self._go_cache: dict[int, GameObjectNode] = {}
        self.container_by_stem: dict[str, int] = {}
        for k, pptr in self.env.container.items():
            self.container_by_stem[Path(k).stem.lower()] = pptr.path_id

    def _ensure_transforms(self) -> None:
        if self._tf_map is not None:
            return
        self._tf_map = {}
        self._go_to_tf = {}
        for o in self.env.objects:
            if o.type.name == "Transform":
                tt = o.read_typetree()
                self._tf_map[o.path_id] = tt
                gpid = tt["m_GameObject"]["m_PathID"]
                self._go_to_tf[gpid] = tt

    def get_component(self, pid: int) -> ComponentInfo | None:
        if not pid:
            return None
        if pid in self._comp_cache:
            return self._comp_cache[pid]
        obj = self.by_pid.get(pid)
        if obj is None or obj.type.name != "MonoBehaviour":
            self._comp_cache[pid] = None
            return None
        try:
            tt = obj.read_typetree()
        except Exception:
            self._comp_cache[pid] = None
            return None
        spid = tt.get("m_Script", {}).get("m_PathID", 0)
        cname = self.script_map.get(spid, f"Script({spid})")
        gpid = tt.get("m_GameObject", {}).get("m_PathID", 0)
        fields = {k: v for k, v in tt.items() if not k.startswith("m_")}
        ci = ComponentInfo(pid, gpid, cname, fields)
        self._comp_cache[pid] = ci
        return ci

    def get_go_tree(self, go_pid: int) -> GameObjectNode | None:
        if not go_pid:
            return None
        if go_pid in self._go_cache:
            return self._go_cache[go_pid]
        self._ensure_transforms()
        obj = self.by_pid.get(go_pid)
        if obj is None or obj.type.name != "GameObject":
            return None
        tt = obj.read_typetree()
        node = GameObjectNode(go_pid, tt.get("m_Name", ""), bool(tt.get("m_IsActive", True)))
        self._go_cache[go_pid] = node
        for comp_ref in tt.get("m_Component", []):
            cpid = comp_ref.get("component", {}).get("m_PathID", 0)
            ci = self.get_component(cpid)
            if ci is not None:
                node.components.append(ci)
        tf = self._go_to_tf.get(go_pid) if self._go_to_tf else None
        if tf:
            for ch_ref in tf.get("m_Children", []):
                ch_tf = self._tf_map.get(ch_ref.get("m_PathID", 0)) if self._tf_map else None
                if ch_tf:
                    ch_go = self.get_go_tree(ch_tf["m_GameObject"]["m_PathID"])
                    if ch_go is not None:
                        node.children.append(ch_go)
        return node

    def get_prefab_by_stem(self, stem: str) -> GameObjectNode | None:
        pid = self.container_by_stem.get(stem.lower())
        if pid is None:
            return None
        return self.get_go_tree(pid)

    def get_first_root(self) -> GameObjectNode | None:
        if self.container_by_stem:
            pid = next(iter(self.container_by_stem.values()))
            return self.get_go_tree(pid)
        self._ensure_transforms()
        for tid, tt in (self._tf_map or {}).items():
            if tt.get("m_Father", {}).get("m_PathID", 0) == 0:
                return self.get_go_tree(tt["m_GameObject"]["m_PathID"])
        return None


def find_ab_with_prefix(directory: Path, prefix: str) -> Path | None:
    if not directory.exists():
        return None
    low_prefix = prefix.lower()
    for p in directory.iterdir():
        if p.suffix == ".ab" and p.name.lower().startswith(low_prefix):
            return p
    return None


# =============================================================================
# Global Read-Only Data Context
# =============================================================================

class DataContext:
    def __init__(self) -> None:
        t0 = time.time()
        self.characters: dict[str, Any] = json.loads(
            (CLIENT_DATA_MECHANICS / "character_table.json").read_text(encoding="utf-8")
        )["Characters"]
        self.skills: dict[str, Any] = json.loads(
            (CLIENT_DATA_MECHANICS / "skill_table.json").read_text(encoding="utf-8")
        )["Skills"]
        self.battle_equips: dict[str, Any] = json.loads(
            (CLIENT_DATA_HOTUPDATE / "battle_equip_table.json").read_text(encoding="utf-8")
        )["Equips"]
        ue_raw = json.loads(
            (CLIENT_DATA_HOTUPDATE / "uniequip_table.json").read_text(encoding="utf-8")
        )
        self.char_equip: dict[str, list[str]] = ue_raw["CharEquip"]
        self.equip_dict: dict[str, Any] = ue_raw["EquipDict"]
        self.ranges: dict[str, Any] = json.loads(
            (CLIENT_DATA_HOTUPDATE / "range_table.json").read_text(encoding="utf-8")
        )
        buff_table_path = CLIENT_DATA_HOTUPDATE / "buff_table.json"
        self.buff_db: dict[str, Any] = (
            json.loads(buff_table_path.read_text(encoding="utf-8")).get("Buffs", {})
            if buff_table_path.exists()
            else {}
        )
        catalog_raw = json.loads(ACTION_CATALOG_PATH.read_text(encoding="utf-8"))
        self.version = f"{catalog_raw['meta'].get('clientVersion', '2.8.01')} / Data 80.2.0"
        self.action_catalog: dict[str, dict[str, Any]] = {
            item["name"]: item for item in catalog_raw["items"]
        }
        self.buff_bson = BuffBsonIndex(BUFF_BSON_PATH)

        # Load MonoScript path_id -> m_ClassName map
        ms_env = UnityPy.load(str(MONOSCRIPT_BIN))
        self.script_map: dict[int, str] = {}
        for obj in ms_env.objects:
            if obj.type.name == "MonoScript":
                d = obj.read()
                self.script_map[obj.path_id] = d.m_ClassName

        # Shared Unity prefab bundles (loaded once)
        skills_ab = find_ab_with_prefix(PREFABS_DIR, "[uc]skills.")
        equips_ab = find_ab_with_prefix(PREFABS_DIR, "[uc]equips.")
        proj_ab = find_ab_with_prefix(PREFABS_DIR, "[uc]projectiles.")
        dyn_ab = find_ab_with_prefix(PREFABS_DIR, "[uc]dynamicabilities.")
        self.skills_bundle = ParsedBundle(skills_ab, self.script_map) if skills_ab else None
        self.equips_bundle = ParsedBundle(equips_ab, self.script_map) if equips_ab else None
        self.projectiles_bundle = ParsedBundle(proj_ab, self.script_map) if proj_ab else None
        self.dyn_abilities_bundle = ParsedBundle(dyn_ab, self.script_map) if dyn_ab else None

        # Token bundles in pkgrps/btl_pfb_tokens_*.ab
        self.token_bundles: list[ParsedBundle] = []
        self.token_stem_to_bundle: dict[str, ParsedBundle] = {}
        for p in sorted(PKGRPS_DIR.glob("btl_pfb_tokens_*.ab")):
            pb = ParsedBundle(p, self.script_map)
            self.token_bundles.append(pb)
            for stem in pb.container_by_stem:
                self.token_stem_to_bundle[stem] = pb

        print(
            f"[DataContext] Loaded in {time.time() - t0:.2f}s: "
            f"{len(self.characters)} chars, {len(self.skills)} skills, "
            f"{len(self.buff_bson.offsets)} BSON buff templates, "
            f"{len(self.script_map)} MonoScripts, {len(self.token_stem_to_bundle)} token prefabs."
        )

    def load_char_bundle(self, char_id: str) -> ParsedBundle | None:
        p = find_ab_with_prefix(CHARPACK_DIR, char_id + ".")
        if not p:
            return None
        return ParsedBundle(p, self.script_map)

    def get_token_prefab(self, token_id: str) -> tuple[ParsedBundle | None, GameObjectNode | None]:
        low = token_id.lower()
        pb = self.token_stem_to_bundle.get(low)
        if pb:
            return pb, pb.get_prefab_by_stem(low)
        p = find_ab_with_prefix(CHARPACK_DIR, token_id + ".")
        if p:
            cb = ParsedBundle(p, self.script_map)
            return cb, cb.get_first_root()
        return None, None


# =============================================================================
# Graph Builder Helper (Guarantees Unique IDs & Zero Dangling Edges)
# =============================================================================

class GraphBuilder:
    def __init__(self, graph_id: str, category: str, label: str, sublabel: str = "", skill_index: int | None = None):
        self.graph_id = graph_id
        self.category = category
        self.label = label
        self.sublabel = sublabel
        self.skill_index = skill_index
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self._node_ids: set[str] = set()
        self._counter = 0
        self._edge_counter = 0

    def next_id(self, prefix: str = "n") -> str:
        self._counter += 1
        return f"{self.graph_id}_{prefix}_{self._counter}"

    def add_node(
        self,
        *,
        kind: str,
        title: str,
        class_name: str = "",
        is_presentation: bool = False,
        summary: str = "",
        pins: list[dict[str, Any]] | None = None,
        range_id: str | None = None,
        buff_key: str | None = None,
        target_graph_id: str | None = None,
        wiki_path: str | None = None,
        equip_scope: dict[str, Any] | None = None,
        raw: dict[str, Any] | None = None,
        node_id: str | None = None,
    ) -> str:
        nid = node_id or self.next_id(kind[:3])
        if nid in self._node_ids:
            nid = self.next_id(kind[:3])
        self._node_ids.add(nid)
        node_dict: dict[str, Any] = {
            "id": nid,
            "kind": kind,
            "title": title,
            "className": class_name,
            "isPresentation": bool(is_presentation),
            "summary": summary,
            "pins": pins or [],
            "rangeId": range_id,
            "buffKey": buff_key,
            "targetGraphId": target_graph_id,
            "wikiPath": wiki_path or wiki_path_for(kind, class_name),
            "raw": clean_raw(raw or {}),
        }
        if equip_scope is not None:
            node_dict["equipScope"] = dict(equip_scope)
        self.nodes.append(node_dict)
        return nid

    def tag_equip_scope(self, start_idx: int, equip_scope: dict[str, Any]) -> None:
        for n in self.nodes[start_idx:]:
            n["equipScope"] = dict(equip_scope)

    def tag_presentation(self, start_idx: int) -> None:
        for n in self.nodes[start_idx:]:
            n["isPresentation"] = True

    def add_edge(self, source: str, target: str, edge_type: str = "exec", label: str = "") -> None:
        if source not in self._node_ids or target not in self._node_ids or source == target:
            return
        self._edge_counter += 1
        self.edges.append(
            {
                "id": f"{self.graph_id}_e_{self._edge_counter}",
                "source": source,
                "target": target,
                "edgeType": edge_type,
                "label": label,
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.graph_id,
            "category": self.category,
            "label": self.label,
            "sublabel": self.sublabel,
            "skillIndex": self.skill_index,
            "nodes": self.nodes,
            "edges": self.edges,
        }


# =============================================================================
# Formatting Helpers for Attributes, Buffs, Blackboard Placeholders
# =============================================================================

def bb_placeholder(scope: str, key: str) -> str:
    return f"{{{{bb:{scope}.{key}}}}}"


def format_attr_modifier(mod: dict[str, Any], scope: str, bb_prefix: str = "") -> str:
    atype = mod.get("attributeType", mod.get("AttributeType", -1))
    fitem = mod.get("formulaItem", mod.get("FormulaItem", 0))
    val = mod.get("value", mod.get("Value", 0.0))
    from_bb = bool(mod.get("loadFromBlackboard", mod.get("LoadFromBlackboard", 0)))
    attr_name, default_key = ATTRIBUTE_TYPE_MAP.get(atype, (f"ATTR_{atype}", f"attr_{atype}"))
    key = f"{bb_prefix}{default_key}" if bb_prefix else default_key
    ftype = FORMULA_ITEM_MAP.get(fitem, "ADDITION")

    if from_bb:
        ph = bb_placeholder(scope, key)
        if ftype == "MULTIPLIER":
            return f"{attr_name} +{ph} (倍率)"
        if ftype == "FINAL_SCALER":
            return f"{attr_name} ×(1+{ph})"
        if ftype == "FINAL_ADDITION":
            return f"{attr_name} +{ph} (终算)"
        return f"{attr_name} +{ph}"
    else:
        if ftype == "MULTIPLIER":
            return f"{attr_name} {val * 100:+.1f}%".replace(".0%", "%")
        if ftype == "FINAL_SCALER":
            return f"{attr_name} ×{1 + val:.2f}"
        if ftype == "FINAL_ADDITION":
            return f"{attr_name} {val:+.2f} (终算)".replace(".00", "")
        return f"{attr_name} {val:+.2f}".replace(".00", "")


def extract_buff_attributes(buff_data: dict[str, Any], scope: str, bb_prefix: str = "") -> tuple[list[str], list[str], list[str]]:
    attrs_obj = buff_data.get("attributes") or buff_data.get("Attributes") or {}
    attr_strs: list[str] = []
    for mod in attrs_obj.get("attributeModifiers") or attrs_obj.get("AttributeModifiers") or []:
        attr_strs.append(format_attr_modifier(mod, scope, bb_prefix))

    def decode_flags(raw_flags: Any) -> list[str]:
        out: list[str] = []
        if isinstance(raw_flags, list):
            for fl in raw_flags:
                if isinstance(fl, int):
                    out.append(ABNORMAL_FLAG_MAP.get(fl, f"FLAG_{fl}"))
                elif isinstance(fl, str):
                    out.append(fl)
        return out

    ab_flags = decode_flags(attrs_obj.get("abnormalFlags") or attrs_obj.get("AbnormalFlags"))
    ab_immunes = decode_flags(attrs_obj.get("abnormalImmunes") or attrs_obj.get("AbnormalImmunes"))
    return attr_strs, ab_flags, ab_immunes


def extract_buff_blackboard(buff_data: dict[str, Any]) -> dict[str, Any]:
    bb: dict[str, Any] = {}
    raw_bb = buff_data.get("blackboard") or buff_data.get("Blackboard")
    if isinstance(raw_bb, dict):
        for k, v in raw_bb.items():
            bb[k] = v
    elif isinstance(raw_bb, list):
        for item in raw_bb:
            if isinstance(item, dict) and "key" in item:
                bb[item["key"]] = item.get("valueStr") if item.get("valueStr") else item.get("value", 0)
    return bb


def parse_serialized_actions(actions_field: Any) -> list[dict[str, Any]]:
    if not isinstance(actions_field, dict):
        return []
    s = actions_field.get("SerializedState")
    if not s or not isinstance(s, str):
        return []
    try:
        parsed = json.loads(s)
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
        if isinstance(parsed, dict):
            return [parsed]
    except Exception:
        return []
    return []


def action_short_name(node_dict: dict[str, Any]) -> str:
    t = node_dict.get("$type", "")
    if "+" in t:
        return t.split("+", 1)[1].split(",", 1)[0]
    if t:
        return t.split(",", 1)[0].split(".")[-1]
    return "ActionNode"


# =============================================================================
# Operator Blueprint Compiler
# =============================================================================

class OperatorCompiler:
    def __init__(self, ctx: DataContext, char_id: str) -> None:
        self.ctx = ctx
        self.char_id = char_id
        self.char_data = ctx.characters[char_id]
        self.used_range_ids: set[str] = set()
        # buffKey -> { "data": BuffData dict, "scope": str, "bbPrefix": str, "templateKey": str }
        self.buff_registry: dict[str, dict[str, Any]] = {}
        self.buff_queue: deque[tuple[str, int]] = deque()
        self.mode_names: list[str] = []
        self.skill_mode_links: dict[int, set[int]] = {}
        self.compiled_tokens: list[dict[str, str]] = []
        self.known_token_ids: set[str] = set()

    def register_range(self, range_id: str | None) -> str | None:
        if not range_id or not isinstance(range_id, str):
            return None
        if range_id in self.ctx.ranges:
            self.used_range_ids.add(range_id)
            return range_id
        return None

    def register_buff(
        self,
        buff_key: str,
        buff_data: dict[str, Any] | None = None,
        scope: str = "any",
        bb_prefix: str = "",
        template_key: str | None = None,
        depth: int = 0,
    ) -> str | None:
        if not buff_key:
            buff_key = template_key or ""
        if not buff_key:
            return None
        tkey = template_key or (buff_data or {}).get("templateKey") or (buff_data or {}).get("TemplateKey") or buff_key
        # If buff_key is already registered under a different non-empty templateKey (e.g. module overrides templateKey
        # while keeping the same runtime buffKey, such as logos_t_1 -> logos_e_002_t_1), disambiguate via templateKey
        # so both base and module buff subgraphs are preserved without colliding.
        if buff_key in self.buff_registry:
            ex_tkey = self.buff_registry[buff_key].get("templateKey") or ""
            if tkey and ex_tkey and tkey != ex_tkey and tkey != "empty" and ex_tkey != "empty":
                buff_key = tkey
        if buff_key not in self.buff_registry:
            self.buff_registry[buff_key] = {
                "data": buff_data or {},
                "scope": scope,
                "bbPrefix": bb_prefix,
                "templateKey": tkey,
            }
            if depth <= MAX_BUFF_DEPTH:
                self.buff_queue.append((buff_key, depth))
        else:
            # Enrich if previously registered without inline data
            existing = self.buff_registry[buff_key]
            if not existing["data"] and buff_data:
                existing["data"] = buff_data
            if existing["scope"] == "any" and scope != "any":
                existing["scope"] = scope
            if not existing["templateKey"] and tkey:
                existing["templateKey"] = tkey
        return buff_key

    # -------------------------------------------------------------------------
    # Step 1: Metadata & Ranges Extraction
    # -------------------------------------------------------------------------
    def build_meta(self) -> dict[str, Any]:
        c = self.char_data
        # Register base phase ranges
        for ph in c.get("Phases") or []:
            self.register_range(ph.get("RangeId"))

        # Trait blackboards
        trait_bbs: list[dict[str, Any]] = []
        trait_obj = c.get("Trait")
        if trait_obj and trait_obj.get("Candidates"):
            for cand in trait_obj["Candidates"]:
                uc = cand.get("UnlockCondition") or {}
                self.register_range(cand.get("RangeId"))
                trait_bbs.append(
                    {
                        "phase": uc.get("Phase", 0),
                        "level": uc.get("Level", 1),
                        "bb": dict(cand.get("Blackboard") or {}),
                    }
                )

        # Talents
        talents_meta: list[dict[str, Any]] = []
        for idx, tal in enumerate(c.get("Talents") or []):
            cands = tal.get("Candidates") or []
            if not cands:
                continue
            visible_cands = [x for x in cands if not x.get("IsHideTalent")]
            is_hidden = len(visible_cands) == 0
            use_cands = visible_cands if visible_cands else cands
            top_pk = str(use_cands[-1].get("PrefabKey") or (idx + 1))
            default_name = f"隐藏天赋 ({top_pk})" if is_hidden else f"天赋 {idx + 1}"
            t_name = next((x.get("Name") for x in reversed(use_cands) if x.get("Name")), default_name)
            out_cands = []
            for cand in use_cands:
                uc = cand.get("UnlockCondition") or {}
                self.register_range(cand.get("RangeId"))
                if cand.get("TokenKey"):
                    self.known_token_ids.add(cand["TokenKey"])
                out_cands.append(
                    {
                        "phase": uc.get("Phase", 0),
                        "potential": cand.get("RequiredPotentialRank", 0),
                        "description": strip_rich_tags(cand.get("Description")),
                        "bb": dict(cand.get("Blackboard") or {}),
                        "prefabKey": str(cand.get("PrefabKey") or (idx + 1)),
                        "rangeId": cand.get("RangeId"),
                    }
                )
            talents_meta.append({"index": idx, "name": t_name, "isHidden": is_hidden, "candidates": out_cands})

        # Skills
        skills_meta: list[dict[str, Any]] = []
        for idx, sk_entry in enumerate(c.get("Skills") or []):
            sid = sk_entry.get("SkillId")
            if not sid or sid not in self.ctx.skills:
                continue
            if sk_entry.get("OverrideTokenKey"):
                self.known_token_ids.add(sk_entry["OverrideTokenKey"])
            sk_obj = self.ctx.skills[sid]
            raw_levels = sk_obj.get("Levels") or []
            if not raw_levels:
                continue
            top_lv = raw_levels[-1]
            sp_data = top_lv.get("SpData") or {}
            sp_type_str = SP_TYPE_LABEL.get(sp_data.get("SpType", 0), str(sp_data.get("SpType", "")))
            skill_type_str = SKILL_TYPE_LABEL.get(top_lv.get("SkillType", 0), str(top_lv.get("SkillType", "")))
            levels_out = []
            for lv_i, lv in enumerate(raw_levels, start=1):
                spd = lv.get("SpData") or {}
                rid = self.register_range(lv.get("RangeId"))
                levels_out.append(
                    {
                        "level": lv_i,
                        "spCost": spd.get("SpCost", 0),
                        "initSp": spd.get("InitSp", 0),
                        "duration": lv.get("Duration", 0),
                        "rangeId": rid,
                        "description": strip_rich_tags(lv.get("Description")),
                        "bb": dict(lv.get("Blackboard") or {}),
                    }
                )
            prefab_key = sk_entry.get("OverridePrefabKey") or top_lv.get("PrefabId") or sid
            skills_meta.append(
                {
                    "index": idx,
                    "id": sid,
                    "name": top_lv.get("Name") or sid,
                    "iconId": sk_obj.get("IconId") or sid,
                    "spType": sp_type_str,
                    "skillType": skill_type_str,
                    "prefabKey": prefab_key,
                    "levels": levels_out,
                }
            )

        # Equips (Modules)
        equips_meta: list[dict[str, Any]] = []
        for eq_id in self.ctx.char_equip.get(self.char_id, []):
            eq_info = self.ctx.equip_dict.get(eq_id) or {}
            # Skip base default证章 (Type == 0 / no battle_equip entry)
            battle_eq = self.ctx.battle_equips.get(eq_id)
            if not battle_eq:
                continue
            t1 = eq_info.get("TypeName1") or ""
            t2 = eq_info.get("TypeName2") or ""
            type_name = f"{t1}-{t2}" if t1 and t2 else (t1 or eq_info.get("TypeIcon") or "MOD")
            stages_out = []
            for ph in battle_eq.get("Phases") or []:
                stage_num = ph.get("EquipLevel", 1)
                stage_bb = dict(ph.get("AttributeBlackboard") or {})
                trait_override_parts: list[str] = []
                talent_overrides_by_idx: dict[int, dict[str, Any]] = {}
                talent_override_order: list[int] = []
                parts_info: list[dict[str, Any]] = []
                for part in ph.get("Parts") or []:
                    rk = part.get("ResKey") or None
                    tgt = int(part.get("Target", 0) or 0)
                    is_tok = bool(part.get("IsToken"))

                    part_trait_desc = ""
                    part_trait_bb: dict[str, Any] = {}
                    part_range_id: str | None = None
                    otb = (part.get("OverrideTraitDataBundle") or {}).get("Candidates") or []
                    if otb:
                        top_c = otb[-1]
                        part_range_id = self.register_range(top_c.get("RangeId"))
                        over_d = strip_rich_tags(top_c.get("OverrideDescripton"))
                        add_d = strip_rich_tags(top_c.get("AdditionalDescription"))
                        d_chunks = [x for x in (over_d, add_d) if x]
                        part_trait_desc = "；".join(d_chunks)
                        if part_trait_desc:
                            trait_override_parts.append(part_trait_desc)
                        if top_c.get("Blackboard"):
                            part_trait_bb = dict(top_c["Blackboard"])
                            stage_bb.update(part_trait_bb)

                    part_t_idx: int = -1
                    part_t_name = ""
                    part_t_desc = ""
                    part_t_bb: dict[str, Any] = {}
                    atb = (part.get("AddOrOverrideTalentDataBundle") or {}).get("Candidates") or []
                    if atb:
                        top_t = atb[-1]
                        t_rid = self.register_range(top_t.get("RangeId"))
                        if t_rid:
                            part_range_id = t_rid
                        part_t_idx = int(top_t.get("TalentIndex", -1))
                        part_t_name = top_t.get("Name") or ""
                        part_t_desc = strip_rich_tags(
                            top_t.get("UpgradeDescription") or top_t.get("Description")
                        )
                        part_t_bb = dict(top_t.get("Blackboard") or {})
                        if part_t_idx >= 0:
                            if part_t_idx not in talent_overrides_by_idx:
                                talent_override_order.append(part_t_idx)
                                talent_overrides_by_idx[part_t_idx] = {
                                    "talentIndex": part_t_idx,
                                    "name": part_t_name,
                                    "description": part_t_desc,
                                    "bb": dict(part_t_bb),
                                }
                            else:
                                cur = talent_overrides_by_idx[part_t_idx]
                                # Prefer non-token name/description when available
                                if part_t_name and (not cur["name"] or not is_tok):
                                    cur["name"] = part_t_name
                                if part_t_desc and (not cur["description"] or not is_tok):
                                    cur["description"] = part_t_desc
                                if part_t_bb:
                                    cur["bb"].update(part_t_bb)
                        elif part_t_bb:
                            # TalentIndex == -1 (e.g. trait-like passive buff BB): also merge into stage_bb
                            stage_bb.update(part_t_bb)

                    parts_info.append(
                        {
                            "resKey": rk,
                            "target": tgt,
                            "isToken": is_tok,
                            "talentIndex": part_t_idx,
                            "name": part_t_name,
                            "description": part_t_desc,
                            "traitDesc": part_trait_desc,
                            "bb": part_t_bb if atb else part_trait_bb,
                            "rangeId": part_range_id,
                            "hasTalentBundle": bool(atb),
                            "hasTraitBundle": bool(otb),
                        }
                    )
                talent_overrides = [talent_overrides_by_idx[i] for i in talent_override_order]
                stages_out.append(
                    {
                        "stage": stage_num,
                        "traitOverride": "；".join(dict.fromkeys(trait_override_parts)),
                        "talentOverrides": talent_overrides,
                        "bb": stage_bb,
                        "parts": parts_info,
                    }
                )
            equips_meta.append(
                {
                    "id": eq_id,
                    "name": eq_info.get("UniEquipName") or eq_id,
                    "typeName": type_name,
                    "stages": stages_out,
                }
            )

        # Tokens
        for tid in (c.get("DisplayTokenDict") or {}).keys():
            self.known_token_ids.add(tid)
        tokens_meta: list[dict[str, str]] = []
        for tid in sorted(self.known_token_ids):
            t_char = self.ctx.characters.get(tid)
            pb, root = self.ctx.get_token_prefab(tid)
            if not t_char and not root:
                continue
            t_name = (t_char or {}).get("Name")
            if not t_name and not root:
                continue
            tokens_meta.append({"id": tid, "name": t_name or tid})
            if t_char:
                for ph in t_char.get("Phases") or []:
                    self.register_range(ph.get("RangeId"))
        self.compiled_tokens = tokens_meta

        return {
            "id": self.char_id,
            "name": c.get("Name") or self.char_id,
            "appellation": c.get("Appellation") or "",
            "profession": PROFESSION_MAP.get(c.get("Profession", 0), str(c.get("Profession", ""))),
            "subProfessionId": c.get("SubProfessionId") or "",
            "rarity": int(c.get("Rarity", 0)) + 1,
            "description": strip_rich_tags(c.get("Description")),
            "traitBlackboards": trait_bbs,
            "talents": talents_meta,
            "skills": skills_meta,
            "equips": equips_meta,
            "tokens": tokens_meta,
        }

    # -------------------------------------------------------------------------
    # Step 2: ActionNode Tree Expansion (used by FullInspector & BSON Buffs)
    # -------------------------------------------------------------------------
    def expand_action_list(
        self,
        gb: GraphBuilder,
        parent_id: str,
        actions: list[dict[str, Any]],
        edge_label: str = "exec",
        edge_type: str = "exec",
        scope: str = "any",
        depth: int = 0,
        buff_depth: int = 0,
        node_budget: list[int] | None = None,
        buff_bb: dict[str, Any] | None = None,
    ) -> None:
        if not actions or depth > 8:
            return
        prev_id = parent_id
        first = True
        for idx, act in enumerate(actions):
            if node_budget is not None:
                if node_budget[0] <= 0:
                    return
                node_budget[0] -= 1
            if not isinstance(act, dict):
                continue
            nid = self._add_action_node(gb, act, scope=scope, depth=depth, buff_depth=buff_depth, node_budget=node_budget, buff_bb=buff_bb)
            if first:
                gb.add_edge(prev_id, nid, edge_type=edge_type, label=edge_label)
                first = False
            else:
                gb.add_edge(prev_id, nid, edge_type="exec", label="下一步")
            prev_id = nid

    def _add_action_node(
        self,
        gb: GraphBuilder,
        act: dict[str, Any],
        scope: str,
        depth: int,
        buff_depth: int,
        node_budget: list[int] | None,
        buff_bb: dict[str, Any] | None = None,
    ) -> str:
        sname = action_short_name(act)
        cat_info = self.ctx.action_catalog.get(sname) or {}
        cat = cat_info.get("cat", "")
        summary = cat_info.get("summary") or sname
        is_pres = is_presentation_action(sname, cat)

        # Determine kind
        if is_pres:
            kind = "presentation"
        elif sname in ("IfElse", "IfConditions", "IfNot", "AlwaysNext", "Loop", "ForEachTargetInRange", "AlwaysExecuteNodeList"):
            kind = "flow"
        elif sname == "EmitProjectile":
            kind = "projectile"
        elif "CreateBuff" in sname or "FinishBuff" in sname or "TriggerBuff" in sname or "AssignBuff" in sname:
            kind = "buff"
        else:
            kind = "action"

        pins: list[dict[str, Any]] = []
        buff_key: str | None = None
        range_id: str | None = None
        target_graph_id: str | None = None

        # Extract informative pins
        if act.get("_rangeId"):
            range_id = self.register_range(act.get("_rangeId"))
            if range_id:
                pins.append({"label": "范围", "value": range_id})
        if act.get("_radius"):
            pins.append({"label": "半径", "value": f"{act['_radius']:.2f} 格"})
        if act.get("_targetType") and act.get("_targetType") not in ("TARGET", "BUFF_OWNER"):
            pins.append({"label": "目标", "value": str(act["_targetType"])})
        if act.get("_damageType"):
            pins.append({"label": "伤害类型", "value": str(act["_damageType"])})
        if act.get("_atkScaleKey"):
            pins.append({"label": "倍率键", "value": bb_placeholder(scope, str(act["_atkScaleKey"])), "bbKey": str(act["_atkScaleKey"]), "scope": scope})
        elif act.get("_damageScaleKey"):
            pins.append({"label": "增伤键", "value": bb_placeholder(scope, str(act["_damageScaleKey"])), "bbKey": str(act["_damageScaleKey"]), "scope": scope})
        elif act.get("_scaleKey"):
            pins.append({"label": "缩放键", "value": bb_placeholder(scope, str(act["_scaleKey"])), "bbKey": str(act["_scaleKey"]), "scope": scope})
        if act.get("_blackboardKey"):
            pins.append({"label": "黑板键", "value": bb_placeholder(scope, str(act["_blackboardKey"])), "bbKey": str(act["_blackboardKey"]), "scope": scope})
        if act.get("_bbKey"):
            pins.append({"label": "黑板键", "value": bb_placeholder(scope, str(act["_bbKey"])), "bbKey": str(act["_bbKey"]), "scope": scope})
        if act.get("_key") and isinstance(act.get("_key"), str):
            pins.append({"label": "键名", "value": bb_placeholder(scope, act["_key"]), "bbKey": act["_key"], "scope": scope})
        if act.get("_abilityName"):
            pins.append({"label": "目标能力", "value": str(act["_abilityName"])})
        if act.get("_effectKey"):
            pins.append({"label": "特效", "value": str(act["_effectKey"])})
        if act.get("_audioSignal"):
            pins.append({"label": "音效", "value": str(act["_audioSignal"])})
        if act.get("_projectileKey"):
            pins.append({"label": "弹道", "value": str(act["_projectileKey"])})
        if sname == "SwitchMode":
            m_idx = act.get("_modeIndex")
            if act.get("_loadModeFromBlackboard") and isinstance(buff_bb, dict) and "mode" in buff_bb:
                try:
                    m_idx = int(round(float(buff_bb["mode"])))
                except Exception:
                    pass
            if isinstance(m_idx, int) and m_idx >= 0:
                m_lbl = self.mode_names[m_idx] if m_idx < len(self.mode_names) else f"Mode {m_idx}"
                pins.append({"label": "目标形态", "value": f"Mode {m_idx} ({m_lbl})"})
                if m_idx < len(self.mode_names):
                    target_graph_id = f"mode_{m_idx}"
            if act.get("_restoreDefault"):
                pins.append({"label": "恢复默认", "value": "是 (恢复 Mode 0)"})
        if act.get("_spValue") or act.get("_spKey"):
            val = bb_placeholder(scope, act["_spKey"]) if act.get("_spKey") else str(act.get("_spValue"))
            pins.append({"label": "技力变化", "value": val})
        if act.get("_buffKey") and isinstance(act.get("_buffKey"), str):
            buff_key = act["_buffKey"]
            pins.append({"label": "Buff", "value": buff_key})
            if "CreateBuff" in sname:
                self.register_buff(buff_key, None, scope=scope, depth=buff_depth + 1)
        if act.get("_buffKeys") and isinstance(act.get("_buffKeys"), list):
            keys_str = ", ".join(str(x) for x in act["_buffKeys"][:4])
            if keys_str:
                pins.append({"label": "Buff 列表", "value": keys_str})

        # Inline _buff / _deckBuff.buff / _buffs / _buffDataList / _buffData on CreateBuff / EmitProjectile / etc.
        inline_buffs: list[dict[str, Any]] = []
        if isinstance(act.get("_buff"), dict):
            inline_buffs.append(act["_buff"])
        if isinstance(act.get("_deckBuff"), dict) and isinstance(act["_deckBuff"].get("buff"), dict):
            inline_buffs.append(act["_deckBuff"]["buff"])
        for list_field in ("_buffs", "_buffDataList", "_buffData"):
            if isinstance(act.get(list_field), list):
                for b in act[list_field]:
                    if isinstance(b, dict):
                        inline_buffs.append(b)
        for ib in inline_buffs:
            bk = ib.get("buffKey") or ib.get("templateKey") or ""
            if bk:
                reg_k = self.register_buff(bk, ib, scope=scope, template_key=ib.get("templateKey") or bk, depth=buff_depth + 1)
                if not buff_key:
                    buff_key = reg_k or bk
                pins.append({"label": "施加 Buff", "value": reg_k or bk})

        # Title formatting
        short_summary_head = summary.split("：", 1)[0] if "：" in summary else sname
        if len(short_summary_head) > 18:
            short_summary_head = sname
        title = f"{short_summary_head} ({sname})" if short_summary_head != sname else sname
        if buff_key and "CreateBuff" in sname:
            title = f"施加 Buff：{buff_key}"
        elif sname == "EmitProjectile" and act.get("_projectileKey"):
            title = f"发射弹道：{act['_projectileKey']}"
        elif sname == "SwitchMode":
            if act.get("_restoreDefault"):
                title = "恢复默认形态 (Mode 0)"
            else:
                m_idx = act.get("_modeIndex")
                if act.get("_loadModeFromBlackboard") and isinstance(buff_bb, dict) and "mode" in buff_bb:
                    try:
                        m_idx = int(round(float(buff_bb["mode"])))
                    except Exception:
                        pass
                if isinstance(m_idx, int) and m_idx >= 0:
                    m_lbl = self.mode_names[m_idx] if m_idx < len(self.mode_names) else f"Mode {m_idx}"
                    title = f"切换形态 → Mode {m_idx} ({m_lbl})"

        nid = gb.add_node(
            kind=kind,
            title=title,
            class_name=sname,
            is_presentation=is_pres,
            summary=summary,
            pins=pins,
            range_id=range_id,
            buff_key=buff_key,
            target_graph_id=target_graph_id,
            raw=act,
        )

        # Control-flow recursion
        if sname == "IfElse":
            cond = act.get("_conditionNode")
            if isinstance(cond, dict):
                cid = self._add_action_node(gb, cond, scope=scope, depth=depth + 1, buff_depth=buff_depth, node_budget=node_budget, buff_bb=buff_bb)
                gb.add_edge(nid, cid, edge_type="data", label="条件")
            if isinstance(act.get("_succeedNodes"), list):
                self.expand_action_list(gb, nid, act["_succeedNodes"], edge_label="真 (True)", scope=scope, depth=depth + 1, buff_depth=buff_depth, node_budget=node_budget, buff_bb=buff_bb)
            if isinstance(act.get("_failNodes"), list):
                self.expand_action_list(gb, nid, act["_failNodes"], edge_label="假 (False)", scope=scope, depth=depth + 1, buff_depth=buff_depth, node_budget=node_budget, buff_bb=buff_bb)
        elif sname == "IfConditions":
            is_and = bool(act.get("_isAnd", False))
            for ci, cond in enumerate(act.get("_conditionsNode") or act.get("_conditionNodes") or []):
                if isinstance(cond, dict):
                    cid = self._add_action_node(gb, cond, scope=scope, depth=depth + 1, buff_depth=buff_depth, node_budget=node_budget, buff_bb=buff_bb)
                    gb.add_edge(nid, cid, edge_type="data", label=f"条件{'AND' if is_and else 'OR'} #{ci + 1}")
            if isinstance(act.get("_succeedNodes"), list):
                self.expand_action_list(gb, nid, act["_succeedNodes"], edge_label="真 (True)", scope=scope, depth=depth + 1, buff_depth=buff_depth, node_budget=node_budget, buff_bb=buff_bb)
            if isinstance(act.get("_failNodes"), list):
                self.expand_action_list(gb, nid, act["_failNodes"], edge_label="假 (False)", scope=scope, depth=depth + 1, buff_depth=buff_depth, node_budget=node_budget, buff_bb=buff_bb)
        else:
            # Generic child action lists (Loop._loopBody, AlwaysExecuteNodeList._nodes, ForEachTargetInRange._actions, EmitProjectile._actions, etc.)
            for child_field, child_label in (
                ("_loopBody", "循环体"),
                ("_nodes", "子动作链"),
                ("_actions", "命中/子动作"),
                ("_subNodes", "子动作"),
                ("_actionNodes", "子动作"),
                ("_onHitActions", "命中动作"),
            ):
                child_list = act.get(child_field)
                if isinstance(child_list, list) and child_list:
                    self.expand_action_list(
                        gb,
                        nid,
                        child_list,
                        edge_label=child_label,
                        scope=scope,
                        depth=depth + 1,
                        buff_depth=buff_depth,
                        node_budget=node_budget,
                        buff_bb=buff_bb,
                    )

        return nid

    # -------------------------------------------------------------------------
    # Step 3: Prefab Component Expanders (Selector / Projectile / Buff / Ability)
    # -------------------------------------------------------------------------
    def add_inline_buff_nodes(
        self,
        gb: GraphBuilder,
        parent_id: str,
        buffs: list[dict[str, Any]],
        edge_label: str,
        scope: str,
        bb_prefix: str = "",
        edge_type: str = "exec",
    ) -> None:
        for b in buffs or []:
            if not isinstance(b, dict):
                continue
            bkey = b.get("buffKey") or b.get("templateKey") or ""
            tkey = b.get("templateKey") or bkey
            if not bkey:
                continue
            reg_key = self.register_buff(bkey, b, scope=scope, bb_prefix=bb_prefix, template_key=tkey, depth=0) or bkey
            attrs, ab_flags, ab_immunes = extract_buff_attributes(b, scope, bb_prefix)
            override_str = OVERRIDE_TYPE_MAP.get(b.get("overrideType", 0), "DEFAULT")
            dur_key = b.get("durationKey") or ""
            life = b.get("lifeTime", -1)
            pins: list[dict[str, Any]] = []
            if dur_key:
                pins.append({"label": "持续时长", "value": bb_placeholder(scope, f"{bb_prefix}{dur_key}"), "bbKey": f"{bb_prefix}{dur_key}", "scope": scope})
            elif life and life > 0:
                pins.append({"label": "持续时长", "value": f"{life:.1f}s"})
            if override_str != "DEFAULT":
                pins.append({"label": "覆盖策略", "value": override_str})
            for a_str in attrs[:4]:
                pins.append({"label": "属性修饰", "value": a_str})
            if ab_flags:
                pins.append({"label": "异常标志", "value": ", ".join(ab_flags[:3])})
            if ab_immunes:
                pins.append({"label": "异常免疫", "value": ", ".join(ab_immunes[:3])})

            # Check if BSON template has trigger events
            tpl_doc = self.ctx.buff_bson.get(tkey)
            ev_count = 0
            if tpl_doc and isinstance(tpl_doc.get("eventToActions"), dict):
                ev_count = sum(1 for v in tpl_doc["eventToActions"].values() if isinstance(v, list) and v)
            summary_parts = []
            if attrs:
                summary_parts.append(" / ".join(attrs[:3]))
            if ab_flags:
                summary_parts.append("状态: " + ", ".join(ab_flags[:2]))
            if ab_immunes:
                summary_parts.append("免疫: " + ", ".join(ab_immunes[:2]))
            if ev_count:
                summary_parts.append(f"含 {ev_count} 个触发事件（Buff 子图，点击进入）")
            if not summary_parts:
                summary_parts.append("标记 Buff（用于条件判定/状态标记，见右侧反查）")

            bid = gb.add_node(
                kind="buff",
                title=f"Buff：{reg_key}",
                class_name="BuffData",
                is_presentation=False,
                summary=" · ".join(summary_parts),
                pins=pins,
                buff_key=reg_key,
                raw=b,
            )
            gb.add_edge(parent_id, bid, edge_type=edge_type, label=edge_label)

    def expand_selector_go(
        self,
        gb: GraphBuilder,
        parent_id: str,
        go: GameObjectNode,
        edge_label: str = "索敌与范围",
        default_range_id: str | None = None,
    ) -> None:
        sel_comps = [c for c in go.components if c.class_name in SELECTOR_CLASSES or c.class_name.endswith(("Selector", "Validator", "Range", "Trigger"))]
        if not sel_comps:
            return
        names = [label_for_class(c.class_name) for c in sel_comps]
        classes = [c.class_name for c in sel_comps]
        pins: list[dict[str, Any]] = []
        range_id: str | None = None
        for c in sel_comps:
            f = c.fields
            if "targetSide" in f or "_targetSide" in f:
                ts = f.get("_targetSide", f.get("targetSide"))
                tm = f.get("_targetMotion", f.get("targetMotion"))
                if isinstance(ts, int):
                    pins.append({"label": "阵营", "value": TARGET_SIDE_MAP.get(ts, str(ts))})
                if isinstance(tm, int):
                    pins.append({"label": "移动态", "value": TARGET_MOTION_MAP.get(tm, str(tm))})
            if "_targetOptions" in f and isinstance(f["_targetOptions"], dict):
                to = f["_targetOptions"]
                ts = to.get("targetSide")
                tm = to.get("targetMotion")
                if isinstance(ts, int):
                    pins.append({"label": "校验阵营", "value": TARGET_SIDE_MAP.get(ts, str(ts))})
                if isinstance(tm, int):
                    pins.append({"label": "校验移动态", "value": TARGET_MOTION_MAP.get(tm, str(tm))})
            if c.class_name == "AutoLoadBoxRange":
                range_id = self.register_range(default_range_id)
                if f.get("_useBlackboardRangeId"):
                    pins.append({"label": "动态范围", "value": "按黑板 RangeId 加载"})
            elif c.class_name == "GlobalRange":
                pins.append({"label": "作用范围", "value": "全图"})
            elif c.class_name == "CircleRange" and f.get("_radius"):
                pins.append({"label": "圆形半径", "value": f"{f['_radius']:.2f} 格"})
            if "_maxTarget" in f and f["_maxTarget"]:
                pins.append({"label": "最大目标数", "value": str(f["_maxTarget"])})
        nid = gb.add_node(
            kind="selector",
            title=" + ".join(dict.fromkeys(names))[:40],
            class_name=" / ".join(classes),
            is_presentation=False,
            summary=f"节点 {go.name} · {', '.join(classes)}",
            pins=pins,
            range_id=range_id,
            raw={c.class_name: c.fields for c in sel_comps},
        )
        gb.add_edge(parent_id, nid, edge_type="data", label=edge_label)

    def expand_projectile(
        self,
        gb: GraphBuilder,
        parent_id: str,
        proj_key: str,
        edge_label: str,
        scope: str,
        bb_prefix: str = "",
        default_range_id: str | None = None,
    ) -> None:
        if not proj_key:
            return
        pb = self.ctx.projectiles_bundle
        root = pb.get_prefab_by_stem(proj_key) if pb else None
        if not root:
            # Also try _logic suffix (Arknights splits some projectiles into _logic & _graphic)
            root = pb.get_prefab_by_stem(proj_key + "_logic") if pb else None

        if not root:
            pid = gb.add_node(
                kind="projectile",
                title=f"弹道：{proj_key}",
                class_name="Projectile",
                is_presentation=False,
                summary=f"引用弹道键 {proj_key}",
            )
            gb.add_edge(parent_id, pid, edge_type="exec", label=edge_label)
            return

        # Parse main SimpleProjectile + Movement + HitBehaviour + EffectBehaviour
        main_comp = next((c for c in root.components if "Projectile" in c.class_name), None)
        mov_comps = [c for c in root.components if c.class_name in ("AttachToTarget",) or c.class_name.endswith("Movement")]
        hit_comps = [c for c in root.components if c.class_name.endswith("HitBehaviour")]
        pres_comps = [c for c in root.components if is_presentation_component(c.class_name)]

        pins: list[dict[str, Any]] = []
        summary_parts: list[str] = []
        if mov_comps:
            m_labels = [label_for_class(c.class_name) for c in mov_comps]
            pins.append({"label": "运动模式", "value": " / ".join(m_labels)})
            summary_parts.append("运动: " + "/".join(m_labels))
        if hit_comps:
            h_labels = [label_for_class(c.class_name) for c in hit_comps]
            pins.append({"label": "命中判定", "value": " / ".join(h_labels)})
            summary_parts.append("命中: " + "/".join(h_labels))
            for hc in hit_comps:
                if hc.fields.get("_interval"):
                    pins.append({"label": "判定间隔", "value": f"{hc.fields['_interval']:.2f}s"})
                if hc.fields.get("_radius"):
                    pins.append({"label": "溅射半径", "value": f"{hc.fields['_radius']:.2f} 格"})
        if main_comp:
            mf = main_comp.fields
            if mf.get("_maxHitNum") and mf.get("_maxHitNum") > 1:
                pins.append({"label": "最大命中数", "value": str(mf["_maxHitNum"])})
            if mf.get("_lifeTime") and mf.get("_lifeTime") > 0:
                pins.append({"label": "存活上限", "value": f"{mf['_lifeTime']:.1f}s"})

        p_nid = gb.add_node(
            kind="projectile",
            title=f"弹道：{proj_key}",
            class_name=main_comp.class_name if main_comp else "SimpleProjectile",
            is_presentation=False,
            summary=" · ".join(summary_parts) if summary_parts else f"弹道预制体 {root.name}",
            pins=pins,
            raw=main_comp.fields if main_comp else {},
        )
        gb.add_edge(parent_id, p_nid, edge_type="exec", label=edge_label)

        # Child Selector GOs on projectile
        for ch in root.children:
            self.expand_selector_go(gb, p_nid, ch, edge_label="命中选敌", default_range_id=default_range_id)

        # ActionController buffs & FullInspector actions on SimpleProjectile
        if main_comp:
            ac = main_comp.fields.get("_actionController")
            if isinstance(ac, dict):
                ac_buffs = ac.get("_buffs") or []
                if ac_buffs:
                    self.add_inline_buff_nodes(gb, p_nid, ac_buffs, edge_label="命中挂 Buff", scope=scope, bb_prefix=bb_prefix)
                ac_actions = parse_serialized_actions(ac.get("_actions"))
                if ac_actions:
                    self.expand_action_list(gb, p_nid, ac_actions, edge_label="弹道命中动作", scope=scope)
                for ev_field, ev_lbl in (
                    ("_startActions", "发射动作"),
                    ("_reachActions", "抵达动作"),
                    ("_stopActions", "停止动作"),
                ):
                    ev_acts = parse_serialized_actions(ac.get(ev_field))
                    if ev_acts:
                        self.expand_action_list(gb, p_nid, ev_acts, edge_label=ev_lbl, scope=scope)

        # Presentation components on projectile
        for pc in pres_comps:
            effs = []
            for k in ("_effectsWhenStart", "_effectsWhenReached", "_effectsWhenHit", "_effectsWhenStop"):
                v = pc.fields.get(k)
                if isinstance(v, list):
                    effs.extend(x for x in v if isinstance(x, str) and x)
            pres_id = gb.add_node(
                kind="presentation",
                title=f"{label_for_class(pc.class_name)} ({pc.class_name})",
                class_name=pc.class_name,
                is_presentation=True,
                summary=("特效: " + ", ".join(effs[:4])) if effs else "纯视觉/音效表现组件",
                raw=pc.fields,
            )
            gb.add_edge(p_nid, pres_id, edge_type="modifier", label="视觉表现")

    def expand_ability_component(
        self,
        gb: GraphBuilder,
        bundle: ParsedBundle,
        parent_id: str,
        comp: ComponentInfo,
        edge_label: str,
        scope: str,
        default_range_id: str | None = None,
        visited_pids: set[int] | None = None,
        depth: int = 0,
    ) -> str | None:
        if visited_pids is None:
            visited_pids = set()
        if comp.path_id in visited_pids or depth > MAX_ABILITY_DEPTH:
            return None
        visited_pids.add(comp.path_id)

        cname = comp.class_name
        f = comp.fields
        go = bundle.get_go_tree(comp.go_path_id)
        go_name = go.name if go else ""
        meta = f.get("_metadata") if isinstance(f.get("_metadata"), dict) else {}
        bb_prefix = (meta.get("blackboardPrefix") or "")
        if bb_prefix and not bb_prefix.endswith("@"):
            bb_prefix = bb_prefix + "@"
        alias = meta.get("namedAsAlias") or ""

        is_pres = is_presentation_component(cname)
        if is_pres:
            kind = "presentation"
        elif cname in COMPOSITE_ABILITY_CLASSES:
            kind = "flow"
        else:
            kind = "ability"

        pins: list[dict[str, Any]] = []
        summary_parts: list[str] = []
        target_graph_id: str | None = None

        # Damage / Attack parameters
        if "_damageType" in f:
            dt = DAMAGE_TYPE_LABEL.get(f["_damageType"], str(f["_damageType"]))
            pins.append({"label": "伤害类型", "value": dt})
            summary_parts.append(f"{dt}伤害")
        if "_atkScaleKey" in f and f["_atkScaleKey"]:
            key = f"{bb_prefix}{f['_atkScaleKey']}"
            pins.append({"label": "攻击倍率", "value": bb_placeholder(scope, key), "bbKey": key, "scope": scope})
            summary_parts.append(f"倍率 {bb_placeholder(scope, key)}")
        elif "_atkScale" in f and f["_atkScale"] not in (None, 1.0):
            pins.append({"label": "攻击倍率", "value": f"{f['_atkScale']:.2f}x"})
        if "_additionalTimes" in f and f["_additionalTimes"]:
            pins.append({"label": "连击次数", "value": f"{1 + int(f['_additionalTimes'])} 段"})
            summary_parts.append(f"{1 + int(f['_additionalTimes'])} 连击")
        if cname == "ActiveAbilityWrapper":
            if f.get("_isInfinity"):
                pins.append({"label": "持续", "value": "持续至解绑"})
            elif f.get("_durationKey"):
                dk = f"{bb_prefix}{f['_durationKey']}"
                pins.append({"label": "持续时长", "value": bb_placeholder(scope, dk), "bbKey": dk, "scope": scope})
        if cname == "SpawnTokenOnTileByIDAbility" and f.get("_tokenId"):
            tid = f["_tokenId"]
            self.known_token_ids.add(tid)
            pins.append({"label": "召唤物", "value": tid})
            summary_parts.append(f"召唤 {tid}")
            target_graph_id = f"token_{tid}"
        if cname in ("ToggleablePassiveBuffAbility", "ToggleablePassiveAbilityGroup"):
            if f.get("_isInverseToggle"):
                pins.append({"label": "开关逻辑", "value": "条件不满足时生效（反转）"})
                summary_parts.append("条件反转生效")
            else:
                pins.append({"label": "开关逻辑", "value": "条件满足时生效"})
        if alias:
            pins.append({"label": "能力别名", "value": alias})
        if bb_prefix:
            pins.append({"label": "黑板前缀", "value": bb_prefix})

        base_lbl = label_for_class(cname)
        title_suffix = f" · {alias or go_name}" if (alias or (go_name and go_name.lower() not in cname.lower())) else ""
        title = f"{base_lbl}{title_suffix}"

        nid = gb.add_node(
            kind=kind,
            title=title,
            class_name=cname,
            is_presentation=is_pres,
            summary=" · ".join(summary_parts) if summary_parts else f"{base_lbl} ({cname})",
            pins=pins,
            target_graph_id=target_graph_id,
            raw=f,
        )
        gb.add_edge(parent_id, nid, edge_type="exec", label=edge_label)

        # 1. Selector / Validator / ToggleChecker references
        checker_pid = (f.get("_checker") or {}).get("m_PathID", 0) if isinstance(f.get("_checker"), dict) else 0
        sel_pptr = f.get("_selector")
        if isinstance(sel_pptr, dict) and sel_pptr.get("m_PathID"):
            scomp = bundle.get_component(sel_pptr["m_PathID"])
            if scomp:
                sgo = bundle.get_go_tree(scomp.go_path_id)
                if sgo:
                    self.expand_selector_go(gb, nid, sgo, edge_label="索敌触发", default_range_id=default_range_id)
        elif go:
            # Check child Trigger GO if _selector wasn't explicitly wired or sibling Range/Validator on same GO
            trig_go = go.find_child("Trigger")
            if trig_go:
                self.expand_selector_go(gb, nid, trig_go, edge_label="索敌触发", default_range_id=default_range_id)
            same_go_sels = [
                c
                for c in go.components
                if c.class_name in SELECTOR_CLASSES
                and c.path_id != comp.path_id
                and c.path_id != checker_pid
                and not c.class_name.endswith("ToggleChecker")
            ]
            if same_go_sels:
                self.expand_selector_go(gb, nid, go, edge_label="范围与校验", default_range_id=default_range_id)

        for ref_field, ref_lbl in (
            ("_targetValidator", "目标校验"),
            ("_projectileValidator", "弹道校验"),
            ("_checker", "开关条件"),
        ):
            rp = f.get(ref_field)
            if isinstance(rp, dict) and rp.get("m_PathID"):
                rcomp = bundle.get_component(rp["m_PathID"])
                if rcomp and rcomp.go_path_id != comp.go_path_id:
                    rgo = bundle.get_go_tree(rcomp.go_path_id)
                    if rgo:
                        self.expand_selector_go(gb, nid, rgo, edge_label=ref_lbl, default_range_id=default_range_id)
                elif rcomp and ref_field == "_checker":
                    # Add dedicated checker node for Toggleable*
                    cf = rcomp.fields
                    cpins = []
                    if cf.get("_oneOfTags"):
                        cpins.append({"label": "地图标签", "value": ", ".join(cf["_oneOfTags"])})
                    if "_maxHpRatio" in cf:
                        cpins.append({"label": "血量区间", "value": f"{cf.get('_minHpRatio', 0):.0%} ~ {cf['_maxHpRatio']:.0%}"})
                    if cf.get("_checkRoguelikeMode"):
                        cpins.append({"label": "限定模式", "value": "集成战略 (Roguelike)"})
                    cid = gb.add_node(
                        kind="selector",
                        title=label_for_class(rcomp.class_name),
                        class_name=rcomp.class_name,
                        is_presentation=False,
                        summary=f"条件切换检测 ({rcomp.class_name})",
                        pins=cpins,
                        raw=cf,
                    )
                    gb.add_edge(nid, cid, edge_type="data", label="开关条件")

        # 2. Composite child abilities (_abilities / _wrappedAbilities)
        for list_field, lbl_prefix in (("_abilities", "子能力"), ("_wrappedAbilities", "包装能力")):
            sub_refs = f.get(list_field)
            if isinstance(sub_refs, list):
                for idx, ref in enumerate(sub_refs, start=1):
                    if isinstance(ref, dict) and ref.get("m_PathID"):
                        sub_comp = bundle.get_component(ref["m_PathID"])
                        if sub_comp:
                            elbl = (
                                f"并行 #{idx}"
                                if cname == "AbilityParallelGroup"
                                else f"优先级 #{idx}"
                                if cname == "AbilityFirstSucceedGroup"
                                else f"随机 #{idx}"
                                if cname == "AbilityRandomGroup"
                                else f"{lbl_prefix} #{idx}"
                            )
                            self.expand_ability_component(
                                gb,
                                bundle,
                                nid,
                                sub_comp,
                                edge_label=elbl,
                                scope=scope,
                                default_range_id=default_range_id,
                                visited_pids=visited_pids,
                                depth=depth + 1,
                            )

        # 3. Projectiles
        proj_keys: list[tuple[str, str]] = []
        if f.get("_projectileKey"):
            proj_keys.append((f["_projectileKey"], "发射弹道"))
        if f.get("_duoProjectileKey"):
            proj_keys.append((f["_duoProjectileKey"], "副弹道"))
        if f.get("_additionalProjectile"):
            proj_keys.append((f["_additionalProjectile"], "连发弹道"))
        for ek in f.get("_extraProjectileKeys") or []:
            if isinstance(ek, str) and ek:
                proj_keys.append((ek, "额外弹道"))
        for ak in f.get("_additionalProjectiles") or []:
            if isinstance(ak, str) and ak:
                proj_keys.append((ak, "连发弹道"))
        seen_pk: set[str] = set()
        for pk, plbl in proj_keys:
            if pk not in seen_pk:
                seen_pk.add(pk)
                self.expand_projectile(gb, nid, pk, edge_label=plbl, scope=scope, bb_prefix=bb_prefix, default_range_id=default_range_id)

        # 4. Inline Buffs
        for bf_field, bf_lbl in (
            ("_buffs", "挂载 Buff"),
            ("_activeBuffs", "施放 Buff"),
            ("_passiveBuffs", "被动 Buff"),
            ("_unmanagedBuffsWhenToggleOn", "开启挂 Buff"),
            ("_buffsWhenToggleOff", "关闭挂 Buff"),
            ("_buffsToToken", "赋予召唤物 Buff"),
            ("_buffsToExistToken", "叠加召唤物 Buff"),
            ("_projectileBuffs", "弹道附加 Buff"),
        ):
            blist = f.get(bf_field)
            if isinstance(blist, list) and blist:
                self.add_inline_buff_nodes(gb, nid, blist, edge_label=bf_lbl, scope=scope, bb_prefix=bb_prefix)

        # 5. FullInspector inline actions (_actions, _projectileActions)
        for act_field, act_lbl in (("_actions", "执行动作链"), ("_projectileActions", "弹道动作链")):
            acts = parse_serialized_actions(f.get(act_field))
            if acts:
                self.expand_action_list(gb, nid, acts, edge_label=act_lbl, scope=scope)

        # 6. Same-GO Behaviours & Presentation components
        if go:
            for sib in go.components:
                if sib.path_id == comp.path_id or sib.path_id in visited_pids:
                    continue
                sc = sib.class_name
                if sc in SELECTOR_CLASSES or sc in SKILL_CLASSES or sc in TALENT_CLASSES or sc in ("UnitMode", "Character"):
                    continue
                if sc in ABILITY_BEHAVIOUR_CLASSES or sc.endswith("Behaviour") or is_presentation_component(sc):
                    visited_pids.add(sib.path_id)
                    self._expand_behaviour_component(gb, bundle, nid, sib, scope=scope, bb_prefix=bb_prefix, default_range_id=default_range_id, visited_pids=visited_pids, depth=depth + 1)

        return nid

    def _expand_behaviour_component(
        self,
        gb: GraphBuilder,
        bundle: ParsedBundle,
        parent_id: str,
        comp: ComponentInfo,
        scope: str,
        bb_prefix: str = "",
        default_range_id: str | None = None,
        visited_pids: set[int] | None = None,
        depth: int = 0,
    ) -> None:
        cname = comp.class_name
        f = comp.fields
        is_pres = is_presentation_component(cname)
        kind = "presentation" if is_pres else "ability"

        # Determine event edge label
        ev_label = "挂载行为"
        if cname == "AbilityEventCounter":
            ce = ABILITY_EVENT_LABELS.get(f.get("_countEvent", 4), "OnSpellOn")
            ev_label = f"{ce} 计次"
        elif cname == "BuffAfterAffecting":
            ev_label = "OnDetach / 结束后"
        elif cname == "BuffDuringSkill":
            ev_label = "技能持续期间"
        elif cname == "BuffDuringCastingFixed":
            ev_label = "OnCastStart ~ OnCastEnd"
        elif cname == "BuffToOwner":
            ev_label = ABILITY_EVENT_LABELS.get(f.get("_runActionOnEvent", 2), "OnCastStart")
        elif cname == "BuffToOwnerDuringAbility":
            se = ABILITY_EVENT_LABELS.get(f.get("_startEvent", 2), "OnCastStart")
            ee = ABILITY_EVENT_LABELS.get(f.get("_endEvent", 3), "OnCastEnd")
            ev_label = f"{se} ~ {ee}"
        elif cname == "BuffToCastTargets":
            ev_label = "OnCastStart 目标"
        elif cname == "ExtraAbilities":
            ev_label = "联动能力"
        elif is_pres:
            ev_label = "视觉/动画表现"

        pins: list[dict[str, Any]] = []
        summary_parts: list[str] = []
        if cname == "AbilityEventCounter":
            cnt = f.get("_triggerTimeCount", 0)
            exp = f.get("_expendPerTrigger", 1)
            pins.append({"label": "计数上限", "value": bb_placeholder(scope, "trigger_time"), "bbKey": "trigger_time", "scope": scope})
            if cnt:
                pins.append({"label": "默认次数", "value": str(cnt)})
            if exp and exp != 1:
                pins.append({"label": "每次消耗", "value": str(exp)})
            summary_parts.append(f"弹药/计次上限 {bb_placeholder(scope, 'trigger_time')}（默认 {cnt}，单次消耗 {exp}）")
        elif cname == "ProjectileMoveScaleBehaviour":
            pins.append({"label": "移速倍率", "value": f"{f.get('_moveScale', 1.0):.2f}x"})
        elif cname == "Svash2DeckAuraBehaviour":
            if f.get("_cardBuffKey"):
                pins.append({"label": "卡面 Buff", "value": f["_cardBuffKey"]})
        elif cname in ("ThreePartOneshotAnimation", "ThreePartChannelingAnimation"):
            d = f.get("_default") or {}
            anims = [d.get(k) for k in ("beginAnim", "loopAnim", "endAnim") if d.get(k)]
            if anims:
                summary_parts.append("动画: " + " → ".join(anims))
        elif cname == "UberEffectEmitter":
            effs = []
            for ek in ("_castEffects", "_hitEffects", "_attachEffects"):
                for item in f.get(ek) or []:
                    if isinstance(item, dict):
                        for e in item.get("_effects") or []:
                            if e:
                                effs.append(e)
            if effs:
                summary_parts.append("特效: " + ", ".join(list(dict.fromkeys(effs))[:4]))

        nid = gb.add_node(
            kind=kind,
            title=label_for_class(cname),
            class_name=cname,
            is_presentation=is_pres,
            summary=" · ".join(summary_parts) if summary_parts else f"{label_for_class(cname)} ({cname})",
            pins=pins,
            raw=f,
        )
        gb.add_edge(parent_id, nid, edge_type="modifier" if is_pres else "exec", label=ev_label)

        # Expand buffs inside behaviour
        if isinstance(f.get("_buffs"), list) and f["_buffs"]:
            self.add_inline_buff_nodes(gb, nid, f["_buffs"], edge_label="施加 Buff", scope=scope, bb_prefix=bb_prefix)
        if isinstance(f.get("_deckBuffs"), list) and f["_deckBuffs"]:
            deck_buff_datas = [db["buff"] for db in f["_deckBuffs"] if isinstance(db, dict) and isinstance(db.get("buff"), dict)]
            if deck_buff_datas:
                self.add_inline_buff_nodes(gb, nid, deck_buff_datas, edge_label="待部署手牌 Buff", scope=scope, bb_prefix=bb_prefix)

        # Expand ExtraAbilities
        if cname == "ExtraAbilities" and isinstance(f.get("_abilities"), list):
            for idx, ref in enumerate(f["_abilities"], start=1):
                if isinstance(ref, dict) and ref.get("m_PathID"):
                    sub = bundle.get_component(ref["m_PathID"])
                    if sub:
                        self.expand_ability_component(
                            gb,
                            bundle,
                            nid,
                            sub,
                            edge_label=f"附加能力 #{idx}",
                            scope=scope,
                            default_range_id=default_range_id,
                            visited_pids=visited_pids,
                            depth=depth + 1,
                        )

    # -------------------------------------------------------------------------
    # Step 4: Compile Mode Subgraphs
    # -------------------------------------------------------------------------
    def compile_modes(self, char_bundle: ParsedBundle, root_go: GameObjectNode, default_range_id: str | None) -> list[dict[str, Any]]:
        char_comp = next((c for c in root_go.components if c.class_name == "Character"), None)
        mode_refs = (char_comp.fields.get("_modes") or []) if char_comp else []
        mode_graphs: list[dict[str, Any]] = []
        self.mode_names = []

        for m_idx, mref in enumerate(mode_refs):
            mpid = mref.get("m_PathID", 0) if isinstance(mref, dict) else 0
            mcomp = char_bundle.get_component(mpid)
            if not mcomp:
                continue
            mgo = char_bundle.get_go_tree(mcomp.go_path_id)
            mname = mgo.name if mgo else f"Mode {m_idx}"
            self.mode_names.append(mname)

            gb = GraphBuilder(
                graph_id=f"mode_{m_idx}",
                category="mode",
                label=f"形态 {m_idx}：{mname}",
                sublabel="普攻与形态常驻能力",
                skill_index=None,
            )
            mf = mcomp.fields
            root_nid = gb.add_node(
                kind="event",
                title=f"形态 {m_idx}：{mname}",
                class_name="UnitMode",
                is_presentation=False,
                summary=f"UnitMode[{m_idx}] · 挂载主攻击、战斗及形态光环能力",
                range_id=default_range_id,
                raw=mf,
            )

            visited: set[int] = set()
            # _attack, _combat, _generalAbilities
            for field_name, lbl in (("_attack", "主攻击 (Attack)"), ("_combat", "战斗能力 (Combat)")):
                ref = mf.get(field_name)
                if isinstance(ref, dict) and ref.get("m_PathID"):
                    acomp = char_bundle.get_component(ref["m_PathID"])
                    if acomp:
                        self.expand_ability_component(gb, char_bundle, root_nid, acomp, edge_label=lbl, scope="any", default_range_id=default_range_id, visited_pids=visited)
            for idx, ref in enumerate(mf.get("_generalAbilities") or [], start=1):
                if isinstance(ref, dict) and ref.get("m_PathID"):
                    acomp = char_bundle.get_component(ref["m_PathID"])
                    if acomp:
                        self.expand_ability_component(gb, char_bundle, root_nid, acomp, edge_label=f"形态通用能力 #{idx}", scope="any", default_range_id=default_range_id, visited_pids=visited)

            # Direct children of UnitMode GO that carry unvisited Ability components (e.g. TraitAura)
            if mgo:
                for ch in mgo.children:
                    for c in ch.components:
                        if c.path_id in visited:
                            continue
                        if c.class_name in SELECTOR_CLASSES or is_presentation_component(c.class_name) or c.class_name in ABILITY_BEHAVIOUR_CLASSES:
                            continue
                        if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name:
                            self.expand_ability_component(gb, char_bundle, root_nid, c, edge_label=f"形态挂载 ({ch.name})", scope="any", default_range_id=default_range_id, visited_pids=visited)
                # Presentation hooker on UnitMode GO (e.g. SimpleUnitAnimatorHooker)
                for sib in mgo.components:
                    if sib.path_id != mcomp.path_id and is_presentation_component(sib.class_name):
                        self._expand_behaviour_component(gb, char_bundle, root_nid, sib, scope="any", visited_pids=visited)

            mode_graphs.append(gb.to_dict())

        return mode_graphs

    # -------------------------------------------------------------------------
    # Step 5: Compile Talents & Equip Overrides Subgraph
    # -------------------------------------------------------------------------
    def _is_ui_only_talent_go(self, go: GameObjectNode) -> bool:
        """Return True if a hidden talent GO only carries UI/presentation plugins (no gameplay mechanics)."""
        has_pres_talent = any(
            is_presentation_component(c.class_name) and "Talent" in c.class_name
            for c in go.components
        )
        if not has_pres_talent:
            return False
        for c in go.components:
            cn = c.class_name
            if is_presentation_component(cn) or cn in SELECTOR_CLASSES or cn in ("EmptyAbility", "EmptyAnimatedAbility"):
                continue
            if cn == "PassiveBuffAbility":
                buffs = c.fields.get("_buffs") or []
                if all(
                    any(k in (b.get("buffKey") or "").lower() for k in ("not_show", "hint", "icon", "ui"))
                    for b in buffs
                    if isinstance(b, dict)
                ):
                    continue
            return False
        return True

    def _collect_talent_folders(self, root_go: GameObjectNode) -> list[GameObjectNode]:
        """Find all non-Mode Talents folders (root/Talents, Others/Direction/Talents, Others/Talents, etc.)."""
        folders: list[GameObjectNode] = []
        seen_pids: set[int] = set()

        def _add(node: GameObjectNode | None) -> None:
            if node is not None and node.path_id not in seen_pids:
                seen_pids.add(node.path_id)
                folders.append(node)

        _add(root_go.find_child("Talents"))
        others = root_go.find_child("Others")
        if others:
            direction = others.find_child("Direction")
            if direction:
                _add(direction.find_child("Talents"))
            _add(others.find_child("Talents"))
        for desc in root_go.find_all_descendants("Talents", skip_names={"Modes", "Graphic", "Effects"}):
            _add(desc)
        return folders

    def _merge_stage_ranges(self, stages: list[int]) -> list[tuple[int, int]]:
        if not stages:
            return []
        s_sorted = sorted(set(stages))
        out: list[tuple[int, int]] = []
        lo = hi = s_sorted[0]
        for s in s_sorted[1:]:
            if s == hi + 1:
                hi = s
            else:
                out.append((lo, hi))
                lo = hi = s
        out.append((lo, hi))
        return out

    def compile_talents(self, char_bundle: ParsedBundle, root_go: GameObjectNode, meta: dict[str, Any], default_range_id: str | None) -> dict[str, Any]:
        gb = GraphBuilder(
            graph_id="talents",
            category="talent",
            label="特性与天赋",
            sublabel="基础特性、天赋 1..2 与模组结构切换",
            skill_index=None,
        )
        root_nid = gb.add_node(
            kind="event",
            title=f"{meta['name']} · 特性与天赋入口",
            class_name="OnBorn",
            is_presentation=False,
            summary=meta["description"] or "干员落地时挂载全部特性、天赋及已装备模组能力",
            range_id=default_range_id,
        )

        # Build prefabKey -> talent_meta map first so we know whether "-1" is a hidden talent (e.g. svash2)
        hidden_prefab_keys: set[str] = set()
        talent_meta_by_key: dict[str, dict[str, Any]] = {}
        for tm in meta["talents"]:
            for cand in tm["candidates"]:
                pk = str(cand.get("prefabKey") or (tm["index"] + 1))
                talent_meta_by_key[pk] = tm
                if tm.get("isHidden"):
                    hidden_prefab_keys.add(pk)
            if not tm.get("isHidden"):
                talent_meta_by_key.setdefault(str(tm["index"] + 1), tm)

        talent_folders = self._collect_talent_folders(root_go)

        # 1. Trait ability (Character._traitAbility, Others/Direction/Talents/-1, Others/Direction/-1, Talents/-1)
        visited: set[int] = set()
        char_comp = next((c for c in root_go.components if c.class_name == "Character"), None)
        trait_pptr = (char_comp.fields.get("_traitAbility") if char_comp else None) or {}
        trait_go: GameObjectNode | None = None
        if isinstance(trait_pptr, dict) and trait_pptr.get("m_PathID"):
            tc = char_bundle.get_component(trait_pptr["m_PathID"])
            if tc:
                trait_go = char_bundle.get_go_tree(tc.go_path_id)

        if not trait_go:
            cand_trait_gos: list[GameObjectNode] = []
            for tf in talent_folders:
                c_neg1 = tf.find_child("-1")
                if c_neg1 is not None:
                    cand_trait_gos.append(c_neg1)
            others = root_go.find_child("Others")
            if others:
                direction = others.find_child("Direction")
                if direction:
                    c_neg1 = direction.find_child("-1")
                    if c_neg1 is not None:
                        cand_trait_gos.append(c_neg1)
            for c_go in cand_trait_gos:
                # Skip "-1" if it is actually a hidden UI plugin talent (e.g. char_1045_svash2)
                if "-1" in hidden_prefab_keys and self._is_ui_only_talent_go(c_go):
                    continue
                trait_go = c_go
                break

        trait_go_pid: int | None = trait_go.path_id if trait_go else None

        trait_nid = gb.add_node(
            kind="flow",
            title=f"职业特性 ({meta['subProfessionId']})",
            class_name="Trait",
            is_presentation=False,
            summary=meta["description"] or "干员分支特性",
            pins=[{"label": k, "value": bb_placeholder("trait", k), "bbKey": k, "scope": "trait"} for k in (meta["traitBlackboards"][-1]["bb"].keys() if meta["traitBlackboards"] else [])][:5],
        )
        gb.add_edge(root_nid, trait_nid, edge_type="scope", label="特性")
        if trait_go:
            self._expand_talent_go_contents(gb, char_bundle, trait_nid, trait_go, scope="trait", default_range_id=default_range_id, visited=visited)

        # Common abilities on Character
        if char_comp and char_comp.fields.get("_commonAbilities"):
            for idx, ref in enumerate(char_comp.fields["_commonAbilities"], start=1):
                if isinstance(ref, dict) and ref.get("m_PathID"):
                    ac = char_bundle.get_component(ref["m_PathID"])
                    if ac:
                        self.expand_ability_component(gb, char_bundle, root_nid, ac, edge_label=f"常驻能力 #{idx}", scope="any", default_range_id=default_range_id, visited_pids=visited)

        # 2. Group base talent child GOs from all Talents folders
        grouped_talent_gos: dict[int, list[GameObjectNode]] = {}
        extra_talent_gos: list[GameObjectNode] = []
        seen_talent_go_pids: set[int] = set()
        for tf in talent_folders:
            for ch in tf.children:
                if ch.path_id == trait_go_pid or ch.path_id in seen_talent_go_pids:
                    continue
                seen_talent_go_pids.add(ch.path_id)
                t_comp = next((c for c in ch.components if c.class_name in TALENT_CLASSES or c.class_name.endswith("Talent")), None)
                key = (t_comp.fields.get("_overwriteTalentKey") if t_comp else "") or ch.name
                tm = talent_meta_by_key.get(str(key)) or talent_meta_by_key.get(ch.name)
                if tm:
                    grouped_talent_gos.setdefault(tm["index"], []).append(ch)
                else:
                    extra_talent_gos.append(ch)

        # Fallback: for visible talents not found in root/Others Talents folders, check Modes/Default/Body/Talents
        # (e.g. char_4152_morphs places Talent 1 under Modes/Default/Body/Talents/1)
        modes_go = root_go.find_child("Modes")
        if modes_go and modes_go.children:
            default_mode_go = modes_go.find_child("Default") or modes_go.children[0]
            body_go = default_mode_go.find_child("Body") if default_mode_go else None
            mode_talents_go = body_go.find_child("Talents") if body_go else None
            if mode_talents_go:
                for ch in mode_talents_go.children:
                    t_comp = next((c for c in ch.components if c.class_name in TALENT_CLASSES or c.class_name.endswith("Talent")), None)
                    key = (t_comp.fields.get("_overwriteTalentKey") if t_comp else "") or ch.name
                    tm = talent_meta_by_key.get(str(key)) or talent_meta_by_key.get(ch.name)
                    if tm and not tm.get("isHidden") and tm["index"] not in grouped_talent_gos:
                        # Avoid pure EmptyAbility placeholders inside Mode/Body/Talents (e.g. logos)
                        has_real = any(
                            c.class_name not in TALENT_CLASSES
                            and c.class_name not in SELECTOR_CLASSES
                            and c.class_name not in ("EmptyAbility", "EmptyAnimatedAbility")
                            for c in ch.components
                        )
                        if has_real:
                            grouped_talent_gos.setdefault(tm["index"], []).append(ch)

        # 3. Pre-analyze module ResKey structural overrides across ALL equip stages (Stage 1 / 2 / 3)
        #    so we know which base talents are replaced by which (equipId, minStage, maxStage).
        eb = self.ctx.equips_bundle
        # Record per-equip structural entries and base talent replacement ranges
        equip_struct_entries: list[dict[str, Any]] = []
        # base_t_idx -> equip_id -> list[stage_num]
        replaced_stages_by_talent: dict[int, dict[str, list[int]]] = {}

        for eq in meta["equips"]:
            eq_id = eq["id"]
            # Group contiguous stages sharing identical (resKey, target, talentIndex, isToken, isReplace)
            # First collect all ResKey occurrences per stage
            occ_by_sig: dict[tuple[Any, ...], list[tuple[int, dict[str, Any], dict[str, Any]]]] = {}
            sig_order: list[tuple[Any, ...]] = []
            for st in eq.get("stages") or []:
                st_num = int(st.get("stage", 1))
                for part in st.get("parts") or []:
                    rk = part.get("resKey")
                    if not rk:
                        continue
                    tgt = int(part.get("target", 0))
                    is_tok = bool(part.get("isToken"))
                    t_idx = int(part.get("talentIndex", -1))
                    ego = eb.get_prefab_by_stem(rk) if eb else None
                    ow_key = ""
                    if ego:
                        tc = next((c for c in ego.components if c.class_name in TALENT_CLASSES or c.class_name.endswith("Talent")), None)
                        if tc:
                            ow_key = str(tc.fields.get("_overwriteTalentKey") or "")
                    # Determine whether this ResKey REPLACES a base talent vs ADDS an extra capability
                    is_replace = bool(
                        tgt == 3
                        and t_idx >= 0
                        and not is_tok
                        and (bool(part.get("name")) or bool(part.get("description")) or "override" in ow_key.lower())
                    )
                    if is_replace:
                        replaced_stages_by_talent.setdefault(t_idx, {}).setdefault(eq_id, []).append(st_num)
                    sig = (rk, tgt, t_idx, is_tok, is_replace)
                    if sig not in occ_by_sig:
                        occ_by_sig[sig] = []
                        sig_order.append(sig)
                    occ_by_sig[sig].append((st_num, st, part))

            for sig in sig_order:
                rk, tgt, t_idx, is_tok, is_replace = sig
                occs = occ_by_sig[sig]
                stage_nums = [x[0] for x in occs]
                # Split into contiguous stage ranges (usually 1 range, e.g. (2,2), (3,3), or merged (2,3) / (1,3))
                for min_s, max_s in self._merge_stage_ranges(stage_nums):
                    # Use the highest stage's part metadata within this span for display
                    span_occs = [x for x in occs if min_s <= x[0] <= max_s]
                    _, top_st, top_part = span_occs[-1]
                    equip_struct_entries.append(
                        {
                            "eq": eq,
                            "resKey": rk,
                            "target": tgt,
                            "talentIndex": t_idx,
                            "isToken": is_tok,
                            "isReplace": is_replace,
                            "minStage": min_s,
                            "maxStage": max_s,
                            "stage": top_st,
                            "part": top_part,
                        }
                    )

        # Build base_replaced_by: talentIndex -> [{equipId, minStage, maxStage}, ...]
        base_replaced_by: dict[int, list[dict[str, Any]]] = {}
        for t_idx, eq_map in replaced_stages_by_talent.items():
            ranges_list: list[dict[str, Any]] = []
            for eq_id, st_list in eq_map.items():
                for min_s, max_s in self._merge_stage_ranges(st_list):
                    ranges_list.append({"equipId": eq_id, "minStage": min_s, "maxStage": max_s})
            if ranges_list:
                base_replaced_by[t_idx] = ranges_list

        # 4. Emit base talents (normal visible talents + hidden talents)
        talent_name_by_idx: dict[int, str] = {tm["index"]: tm["name"] for tm in meta["talents"]}
        for tm in meta["talents"]:
            t_idx = tm["index"]
            top_c = tm["candidates"][-1] if tm["candidates"] else {}
            t_scope = f"talent{t_idx}"
            matched_gos = grouped_talent_gos.get(t_idx, [])
            start_idx = len(gb.nodes)

            if tm.get("isHidden"):
                pk = str(top_c.get("prefabKey") or t_idx)
                ui_only = bool(matched_gos) and all(self._is_ui_only_talent_go(g) for g in matched_gos)
                # Extract skill restriction hint (_checkValidBySkillIndex) if present
                skill_indices: list[int] = []
                plugin_names: list[str] = []
                for g in matched_gos:
                    for c in g.components:
                        sidx = c.fields.get("_checkValidBySkillIndex")
                        if isinstance(sidx, list):
                            for si in sidx:
                                if isinstance(si, int) and si not in skill_indices:
                                    skill_indices.append(si)
                        pn = c.fields.get("_pluginName")
                        if pn and pn not in plugin_names:
                            plugin_names.append(str(pn))
                skill_hint = ""
                if skill_indices:
                    sk_lbls = "/".join(str(si + 1) for si in sorted(skill_indices))
                    skill_hint = f" · 仅携带 {sk_lbls} 技能生效"
                if ui_only:
                    h_title = f"隐藏 UI 插件 (prefabKey={pk}{skill_hint})"
                    h_summary = ("卡面/提示 UI 插件: " + ", ".join(plugin_names)) if plugin_names else f"隐藏 UI 插件（prefabKey={pk}）"
                    t_nid = gb.add_node(
                        kind="presentation",
                        title=h_title,
                        class_name=next((c.class_name for g in matched_gos for c in g.components if "Talent" in c.class_name), "UICardPluginTalent"),
                        is_presentation=True,
                        summary=h_summary,
                    )
                    gb.add_edge(root_nid, t_nid, edge_type="modifier", label=f"隐藏 UI ({pk})")
                    for tgo in matched_gos:
                        self._expand_talent_go_contents(gb, char_bundle, t_nid, tgo, scope=t_scope, default_range_id=top_c.get("rangeId") or default_range_id, visited=visited)
                    gb.tag_presentation(start_idx)
                else:
                    h_title = f"隐藏机制天赋 (prefabKey={pk}{skill_hint})"
                    t_nid = gb.add_node(
                        kind="event",
                        title=h_title,
                        class_name="Talent",
                        is_presentation=False,
                        summary=top_c.get("description") or f"隐藏机制天赋（prefabKey={pk}）",
                        range_id=top_c.get("rangeId"),
                    )
                    gb.add_edge(root_nid, t_nid, edge_type="scope", label=f"隐藏天赋 ({pk})")
                    for tgo in matched_gos:
                        self._expand_talent_go_contents(gb, char_bundle, t_nid, tgo, scope=t_scope, default_range_id=top_c.get("rangeId") or default_range_id, visited=visited)
                continue

            # Normal visible talent
            t_pins = [
                {"label": k, "value": bb_placeholder(t_scope, k), "bbKey": k, "scope": t_scope}
                for k in list((top_c.get("bb") or {}).keys())[:5]
            ]
            t_nid = gb.add_node(
                kind="event",
                title=f"天赋 {t_idx + 1}：{tm['name']}",
                class_name="Talent",
                is_presentation=False,
                summary=top_c.get("description", ""),
                pins=t_pins,
                range_id=top_c.get("rangeId"),
            )
            gb.add_edge(root_nid, t_nid, edge_type="scope", label=f"天赋 {t_idx + 1}")
            for tgo in matched_gos:
                self._expand_talent_go_contents(gb, char_bundle, t_nid, tgo, scope=t_scope, default_range_id=top_c.get("rangeId") or default_range_id, visited=visited)

            if t_idx in base_replaced_by:
                gb.tag_equip_scope(
                    start_idx,
                    {
                        "mode": "base_only",
                        "talentIndex": t_idx,
                        "replacedByEquipStages": base_replaced_by[t_idx],
                    },
                )

        # Extra unmapped talent GOs
        for ego in extra_talent_gos:
            t_comp = next((c for c in ego.components if "Talent" in c.class_name), None)
            is_pres = bool(t_comp and is_presentation_component(t_comp.class_name)) or self._is_ui_only_talent_go(ego)
            start_idx = len(gb.nodes)
            enid = gb.add_node(
                kind="presentation" if is_pres else "ability",
                title=f"附加天赋节点：{ego.name}",
                class_name=t_comp.class_name if t_comp else "Talent",
                is_presentation=is_pres,
                summary=label_for_class(t_comp.class_name) if t_comp else ego.name,
            )
            gb.add_edge(root_nid, enid, edge_type="modifier" if is_pres else "scope", label="附加组件")
            self._expand_talent_go_contents(gb, char_bundle, enid, ego, scope="any", default_range_id=default_range_id, visited=visited)
            if is_pres:
                gb.tag_presentation(start_idx)

        # 5. Emit module (equip_only) structural replacement & addition subtrees from [uc]equips
        for entry in equip_struct_entries:
            eq = entry["eq"]
            eq_id = eq["id"]
            rk = entry["resKey"]
            tgt = entry["target"]
            t_idx = entry["talentIndex"]
            is_tok = entry["isToken"]
            is_replace = entry["isReplace"]
            min_s = entry["minStage"]
            max_s = entry["maxStage"]
            top_st = entry["stage"]
            part = entry["part"]
            stage_lbl = f"Lv{min_s}" if min_s == max_s else f"Lv{min_s}~{max_s}"

            start_idx = len(gb.nodes)
            ego = eb.get_prefab_by_stem(rk) if eb else None
            part_bb = part.get("bb") or {}

            if is_replace:
                t_scope = f"talent{t_idx}"
                disp_name = part.get("name") or talent_name_by_idx.get(t_idx, f"天赋 {t_idx + 1}")
                disp_desc = part.get("description") or ""
                eq_pins = [
                    {"label": k, "value": bb_placeholder(t_scope, k), "bbKey": k, "scope": t_scope}
                    for k in list(part_bb.keys())[:5]
                ]
                parent_nid = root_nid
                edge_lbl = f"天赋 {t_idx + 1}（{eq['typeName']} {stage_lbl}）"
                edge_t = "scope"
                hdr_nid = gb.add_node(
                    kind="event",
                    title=f"天赋 {t_idx + 1}：{disp_name}（{eq['typeName']} {stage_lbl}）",
                    class_name="Talent",
                    is_presentation=False,
                    summary=disp_desc or f"模组 {eq['name']} ({stage_lbl}) 替换天赋 {t_idx + 1}",
                    pins=eq_pins,
                    range_id=part.get("rangeId"),
                    raw={"equipId": eq_id, "typeName": eq["typeName"], "resKey": rk, "minStage": min_s, "maxStage": max_s, "talentIndex": t_idx},
                )
                scope_talent_idx = t_idx
                expand_scope = t_scope
            elif tgt in (1, 2, 5):
                disp_desc = part.get("traitDesc") or top_st.get("traitOverride") or f"模组 {eq['name']} 特性强化"
                eq_pins = [
                    {"label": k, "value": bb_placeholder("trait", k), "bbKey": k, "scope": "trait"}
                    for k in list(part_bb.keys())[:5]
                ]
                parent_nid = trait_nid
                edge_lbl = f"模组特性（{eq['typeName']} {stage_lbl}）"
                edge_t = "modifier"
                hdr_nid = gb.add_node(
                    kind="ability",
                    title=f"模组特性：{eq['typeName']}（{stage_lbl}）",
                    class_name="UniEquipTrait",
                    is_presentation=False,
                    summary=disp_desc,
                    pins=eq_pins,
                    range_id=part.get("rangeId"),
                    raw={"equipId": eq_id, "typeName": eq["typeName"], "resKey": rk, "minStage": min_s, "maxStage": max_s, "target": tgt},
                )
                scope_talent_idx = -1
                expand_scope = "trait"
            else:
                # Additive Target==3 part (TalentIndex == -1, IsToken == True, or extra non-replacing talent ability)
                expand_scope = f"talent{t_idx}" if t_idx >= 0 else "trait"
                disp_name = part.get("name") or (f"召唤物天赋 {t_idx + 1}" if is_tok and t_idx >= 0 else (talent_name_by_idx.get(t_idx) if t_idx >= 0 else eq["name"]))
                disp_desc = part.get("description") or top_st.get("traitOverride") or f"模组 {eq['name']} ({stage_lbl}) 新增机制"
                eq_pins = [
                    {"label": k, "value": bb_placeholder(expand_scope, k), "bbKey": k, "scope": expand_scope}
                    for k in list(part_bb.keys())[:5]
                ]
                parent_nid = trait_nid if (t_idx < 0 and not is_tok) else root_nid
                tok_tag = " · 召唤物" if is_tok else ""
                edge_lbl = f"模组新增（{eq['typeName']} {stage_lbl}{tok_tag}）"
                edge_t = "modifier"
                hdr_nid = gb.add_node(
                    kind="event",
                    title=f"模组新增：{disp_name}（{eq['typeName']} {stage_lbl}{tok_tag}）",
                    class_name="Talent",
                    is_presentation=False,
                    summary=disp_desc,
                    pins=eq_pins,
                    range_id=part.get("rangeId"),
                    raw={"equipId": eq_id, "typeName": eq["typeName"], "resKey": rk, "minStage": min_s, "maxStage": max_s, "talentIndex": t_idx, "isToken": is_tok},
                )
                scope_talent_idx = -1

            gb.add_edge(parent_nid, hdr_nid, edge_type=edge_t, label=edge_lbl)

            if ego and eb:
                sub_visited: set[int] = set()
                self._expand_talent_go_contents(
                    gb,
                    eb,
                    hdr_nid,
                    ego,
                    scope=expand_scope,
                    default_range_id=part.get("rangeId") or default_range_id,
                    visited=sub_visited,
                    edge_prefix="挂载能力",
                )
            else:
                rnid = gb.add_node(
                    kind="ability",
                    title=f"模组预制体：{rk}",
                    class_name="UniEquipPrefab",
                    is_presentation=False,
                    summary=f"{eq['typeName']} {stage_lbl} · 未在 [uc]equips 找到预制体 {rk}",
                )
                gb.add_edge(hdr_nid, rnid, edge_type="modifier", label="预制体")

            gb.tag_equip_scope(
                start_idx,
                {
                    "mode": "equip_only",
                    "talentIndex": scope_talent_idx,
                    "equipId": eq_id,
                    "minStage": min_s,
                    "maxStage": max_s,
                },
            )

        return gb.to_dict()

    def _expand_talent_go_contents(
        self,
        gb: GraphBuilder,
        bundle: ParsedBundle,
        parent_id: str,
        go: GameObjectNode,
        scope: str,
        default_range_id: str | None,
        visited: set[int],
        edge_prefix: str = "挂载能力",
    ) -> None:
        # Expand abilities on this GO
        found_ab = False
        for c in go.components:
            if c.path_id in visited:
                continue
            if c.class_name in TALENT_CLASSES or c.class_name in SELECTOR_CLASSES or c.class_name in ("Character", "UnitMode"):
                continue
            if is_presentation_component(c.class_name):
                visited.add(c.path_id)
                self._expand_behaviour_component(gb, bundle, parent_id, c, scope=scope, default_range_id=default_range_id, visited_pids=visited)
                continue
            if c.class_name in ABILITY_BEHAVIOUR_CLASSES:
                visited.add(c.path_id)
                self._expand_behaviour_component(gb, bundle, parent_id, c, scope=scope, default_range_id=default_range_id, visited_pids=visited)
                found_ab = True
                continue
            self.expand_ability_component(gb, bundle, parent_id, c, edge_label=edge_prefix, scope=scope, default_range_id=default_range_id, visited_pids=visited)
            found_ab = True

        # Check children if not already expanded via _abilities / _wrappedAbilities
        for ch in go.children:
            for c in ch.components:
                if c.path_id in visited:
                    continue
                if c.class_name in SELECTOR_CLASSES or c.class_name in TALENT_CLASSES:
                    continue
                if is_presentation_component(c.class_name):
                    continue
                if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name or "Talent" in c.class_name:
                    self.expand_ability_component(gb, bundle, parent_id, c, edge_label=f"{edge_prefix} ({ch.name})", scope=scope, default_range_id=default_range_id, visited_pids=visited)
                    found_ab = True

        if not found_ab and go.components:
            # Handle pure DeckBuffTalent / ProbAdditionNextAtkTalent with buffs
            for c in go.components:
                if isinstance(c.fields.get("_buffs"), list) and c.fields["_buffs"]:
                    self.add_inline_buff_nodes(gb, parent_id, c.fields["_buffs"], edge_label=edge_prefix, scope=scope)

    # -------------------------------------------------------------------------
    # Step 6: Compile Skill Subgraphs
    # -------------------------------------------------------------------------
    def compile_skills(self, meta: dict[str, Any], default_range_id: str | None) -> list[dict[str, Any]]:
        skill_graphs: list[dict[str, Any]] = []
        sb = self.ctx.skills_bundle

        for sk in meta["skills"]:
            sk_idx = sk["index"]
            sid = sk["id"]
            sname = sk["name"]
            prefab_key = sk.get("prefabKey") or sid
            top_lv = sk["levels"][-1] if sk["levels"] else {}
            sk_range = top_lv.get("rangeId") or default_range_id

            gb = GraphBuilder(
                graph_id=f"skill_{sk_idx}",
                category="skill",
                label=f"技能 {sk_idx + 1}：{sname}",
                sublabel=f"{sk['spType']} · {sk['skillType']}",
                skill_index=sk_idx,
            )

            sgo = sb.get_prefab_by_stem(prefab_key) if sb else None
            skill_comp = None
            if sgo:
                skill_comp = next((c for c in sgo.components if c.class_name in SKILL_CLASSES), None)
                if not skill_comp:
                    skill_comp = next(
                        (
                            c
                            for c in sgo.components
                            if c.class_name.endswith("Skill")
                            and c.class_name not in ABILITY_BEHAVIOUR_CLASSES
                            and not c.class_name.startswith(("Buff", "Chant"))
                        ),
                        None,
                    )
            sf = skill_comp.fields if skill_comp else {}
            sk_class = skill_comp.class_name if skill_comp else "BasicSkill"

            # Detect mode switches from skill component & skill buffs' BSON SwitchMode
            switched_modes: set[int] = set()
            for mfield in ("_modeIndex", "_attackBlackboardModeIndex", "_defaultModeIndex"):
                mv = sf.get(mfield)
                if isinstance(mv, int) and mv > 0 and mv < len(self.mode_names):
                    switched_modes.add(mv)

            # Build summary & pins with blackboard placeholders
            pins: list[dict[str, Any]] = [
                {"label": "技力消耗", "value": "{{skill.spCost}}", "bbKey": "spCost", "scope": "skill"},
                {"label": "初始技力", "value": "{{skill.initSp}}", "bbKey": "initSp", "scope": "skill"},
                {"label": "持续时间", "value": "{{skill.duration}}", "bbKey": "duration", "scope": "skill"},
                {"label": "回复/触发", "value": f"{sk['spType']} / {sk['skillType']}"},
            ]
            top_bb = top_lv.get("bb") or {}
            if sf.get("_showSpAsBulletMode") or "trigger_time" in top_bb:
                pins.append({"label": "弹药数量", "value": bb_placeholder("skill", "trigger_time"), "bbKey": "trigger_time", "scope": "skill"})
            for k in list(top_bb.keys()):
                if k in ("trigger_time", "duration"):
                    continue
                if len(pins) >= 8:
                    break
                pins.append({"label": k, "value": bb_placeholder("skill", k), "bbKey": k, "scope": "skill"})

            sum_parts = [f"{sk['spType']} · {sk['skillType']}"]
            if sf.get("_showSpAsBulletMode"):
                sum_parts.append(f"弹药 {bb_placeholder('skill', 'trigger_time')} 发")
            if sf.get("_canDiscardRemainingCount") or sk_class == "CastSkillWithSuspendable":
                sum_parts.append("可手动关闭")
            if switched_modes:
                m_str = ", ".join(f"Mode {m} ({self.mode_names[m]})" for m in sorted(switched_modes))
                sum_parts.append(f"切形态 {m_str}")

            root_nid = gb.add_node(
                kind="event",
                title=f"技能 {sk_idx + 1}：{sname}",
                class_name=sk_class,
                is_presentation=False,
                summary=" · ".join(sum_parts),
                pins=pins,
                range_id=sk_range,
                raw=sf,
            )

            visited: set[int] = set()
            if skill_comp:
                visited.add(skill_comp.path_id)

            if sgo and sb:
                # Expand all abilities & behaviours on the skill root GO
                for c in sgo.components:
                    if c.path_id in visited:
                        continue
                    if c.class_name in SELECTOR_CLASSES:
                        continue
                    if c.class_name in ABILITY_BEHAVIOUR_CLASSES or is_presentation_component(c.class_name):
                        visited.add(c.path_id)
                        self._expand_behaviour_component(gb, sb, root_nid, c, scope="skill", default_range_id=sk_range, visited_pids=visited)
                    else:
                        self.expand_ability_component(gb, sb, root_nid, c, edge_label="OnSkillStart", scope="skill", default_range_id=sk_range, visited_pids=visited)

                # Expand _extraAbilities on BasicSkill
                for idx, ref in enumerate(sf.get("_extraAbilities") or [], start=1):
                    if isinstance(ref, dict) and ref.get("m_PathID"):
                        ec = sb.get_component(ref["m_PathID"])
                        if ec:
                            self.expand_ability_component(gb, sb, root_nid, ec, edge_label=f"附加技能能力 #{idx}", scope="skill", default_range_id=sk_range, visited_pids=visited)

                # Expand any child GOs (Triggers or sub-abilities not referenced yet)
                for ch in sgo.children:
                    if ch.name == "Trigger" or any(c.class_name in SELECTOR_CLASSES for c in ch.components):
                        self.expand_selector_go(gb, root_nid, ch, edge_label="技能触发条件", default_range_id=sk_range)
                    for c in ch.components:
                        if c.path_id in visited or c.class_name in SELECTOR_CLASSES or is_presentation_component(c.class_name):
                            continue
                        if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name:
                            self.expand_ability_component(gb, sb, root_nid, c, edge_label=f"子能力 ({ch.name})", scope="skill", default_range_id=sk_range, visited_pids=visited)

                # Also inspect buffs created in this skill graph for SwitchMode inside BSON
                for node in gb.nodes:
                    bk = node.get("buffKey")
                    if bk and bk in self.buff_registry:
                        reg = self.buff_registry[bk]
                        tkey = reg["templateKey"]
                        bb_map = extract_buff_blackboard(reg["data"])
                        doc = self.ctx.buff_bson.get(tkey)
                        if doc:
                            for m_idx in self._scan_switch_modes(doc, bb_map):
                                if 0 < m_idx < len(self.mode_names):
                                    switched_modes.add(m_idx)

            # Add explicit mode-switch jump nodes
            self.skill_mode_links[sk_idx] = switched_modes
            for m_idx in sorted(switched_modes):
                m_lbl = self.mode_names[m_idx] if m_idx < len(self.mode_names) else f"Mode {m_idx}"
                mnid = gb.add_node(
                    kind="flow",
                    title=f"切形态 → 形态 {m_idx}：{m_lbl}",
                    class_name="SwitchMode",
                    is_presentation=False,
                    summary=f"技能生效期间切换至 UnitMode[{m_idx}] ({m_lbl})，点击进入查看该形态完整攻击链",
                    target_graph_id=f"mode_{m_idx}",
                )
                gb.add_edge(root_nid, mnid, edge_type="modifier", label="切换形态")

            skill_graphs.append(gb.to_dict())

        return skill_graphs

    def _scan_switch_modes(self, obj: Any, buff_bb: dict[str, Any] | None = None) -> set[int]:
        found: set[int] = set()
        if isinstance(obj, dict):
            t = obj.get("$type", "")
            if "SwitchMode" in t and not obj.get("_restoreDefault"):
                mi = obj.get("_modeIndex")
                if obj.get("_loadModeFromBlackboard") and isinstance(buff_bb, dict) and "mode" in buff_bb:
                    try:
                        mi = int(round(float(buff_bb["mode"])))
                    except Exception:
                        pass
                if isinstance(mi, int) and mi >= 0:
                    found.add(mi)
            for v in obj.values():
                found.update(self._scan_switch_modes(v, buff_bb))
        elif isinstance(obj, list):
            for v in obj:
                found.update(self._scan_switch_modes(v, buff_bb))
        return found

    # -------------------------------------------------------------------------
    # Step 7: Compile Token Subgraphs
    # -------------------------------------------------------------------------
    def compile_tokens(self) -> list[dict[str, Any]]:
        token_graphs: list[dict[str, Any]] = []
        for tok in self.compiled_tokens:
            tid = tok["id"]
            tname = tok["name"]
            t_char = self.ctx.characters.get(tid) or {}
            t_range = None
            if t_char.get("Phases"):
                t_range = self.register_range(t_char["Phases"][-1].get("RangeId"))

            gb = GraphBuilder(
                graph_id=f"token_{tid}",
                category="token",
                label=f"召唤物：{tname}",
                sublabel=tid,
                skill_index=None,
            )
            root_nid = gb.add_node(
                kind="event",
                title=f"召唤物：{tname}",
                class_name="Token",
                is_presentation=False,
                summary=strip_rich_tags(t_char.get("Description")) or f"召唤物实体 {tid}",
                range_id=t_range,
                wiki_path="/unit/token-and-trap.html",
            )

            tb, tgo = self.ctx.get_token_prefab(tid)
            if tb and tgo:
                visited: set[int] = set()
                t_comp = next(
                    (
                        c
                        for c in tgo.components
                        if c.class_name in ("Character", "Token")
                        or c.class_name.endswith("Token")
                        or "_modes" in c.fields
                        or "_commonAbilities" in c.fields
                    ),
                    None,
                )
                # Modes on token
                for m_idx, mref in enumerate((t_comp.fields.get("_modes") or []) if t_comp else []):
                    mpid = mref.get("m_PathID", 0) if isinstance(mref, dict) else 0
                    mcomp = tb.get_component(mpid)
                    if not mcomp:
                        continue
                    mgo = tb.get_go_tree(mcomp.go_path_id)
                    mname = mgo.name if mgo else f"Mode {m_idx}"
                    mnid = gb.add_node(
                        kind="flow",
                        title=f"形态 {m_idx}：{mname}",
                        class_name="UnitMode",
                        is_presentation=False,
                        summary=f"召唤物 UnitMode[{m_idx}]",
                        range_id=t_range,
                    )
                    gb.add_edge(root_nid, mnid, edge_type="scope", label=f"形态 {m_idx}")
                    for fn, flbl in (("_attack", "攻击"), ("_combat", "战斗")):
                        ref = mcomp.fields.get(fn)
                        if isinstance(ref, dict) and ref.get("m_PathID"):
                            ac = tb.get_component(ref["m_PathID"])
                            if ac:
                                self.expand_ability_component(gb, tb, mnid, ac, edge_label=flbl, scope="any", default_range_id=t_range, visited_pids=visited)
                    if mgo:
                        for ch in mgo.children:
                            for c in ch.components:
                                if c.path_id in visited or c.class_name in SELECTOR_CLASSES or is_presentation_component(c.class_name):
                                    continue
                                if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name:
                                    self.expand_ability_component(gb, tb, mnid, c, edge_label=ch.name, scope="any", default_range_id=t_range, visited_pids=visited)
                        # Also expand Body/GeneralAbilities & Body/Talents inside Token UnitMode/TokenMode
                        # (e.g. nasti_nstbld M1..M6, nasti_nstchr, nasti_nstdef, ironmn_pile1/2)
                        body_go = mgo.find_child("Body")
                        if body_go:
                            ga_go = body_go.find_child("GeneralAbilities")
                            if ga_go:
                                for ch in ga_go.children:
                                    for c in ch.components:
                                        if c.path_id in visited or c.class_name in SELECTOR_CLASSES or is_presentation_component(c.class_name):
                                            continue
                                        if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name or "Buff" in c.class_name:
                                            self.expand_ability_component(gb, tb, mnid, c, edge_label=f"形态能力 ({ch.name})", scope="any", default_range_id=t_range, visited_pids=visited)
                            mtal_go = body_go.find_child("Talents")
                            if mtal_go:
                                for ch in mtal_go.children:
                                    self._expand_talent_go_contents(gb, tb, mnid, ch, scope="any", default_range_id=t_range, visited=visited, edge_prefix=f"形态天赋 ({ch.name})")

                # Root Trait on token (e.g. token_10027_ironmn_pile3)
                trait_go = tgo.find_child("Trait")
                if not trait_go and t_comp:
                    tr_pptr = t_comp.fields.get("_traitAbility") or {}
                    if isinstance(tr_pptr, dict) and tr_pptr.get("m_PathID"):
                        trc = tb.get_component(tr_pptr["m_PathID"])
                        if trc:
                            trait_go = tb.get_go_tree(trc.go_path_id)
                if trait_go:
                    self._expand_talent_go_contents(gb, tb, root_nid, trait_go, scope="any", default_range_id=t_range, visited=visited, edge_prefix="召唤物特性")

                # Talents on token
                tal_folders = self._collect_talent_folders(tgo)
                for tal_go in tal_folders:
                    for ch in tal_go.children:
                        self._expand_talent_go_contents(gb, tb, root_nid, ch, scope="any", default_range_id=t_range, visited=visited, edge_prefix=f"召唤物天赋 ({ch.name})")

                # Common abilities on token (_commonAbilities + CommonAbilities folder fallback)
                if t_comp and t_comp.fields.get("_commonAbilities"):
                    for idx, ref in enumerate(t_comp.fields["_commonAbilities"], start=1):
                        if isinstance(ref, dict) and ref.get("m_PathID"):
                            ac = tb.get_component(ref["m_PathID"])
                            if ac:
                                self.expand_ability_component(gb, tb, root_nid, ac, edge_label=f"常驻能力 #{idx}", scope="any", default_range_id=t_range, visited_pids=visited)
                for ca_folder in tgo.find_all_descendants("CommonAbilities"):
                    for ch in ca_folder.children:
                        for c in ch.components:
                            if c.path_id in visited or c.class_name in SELECTOR_CLASSES or is_presentation_component(c.class_name):
                                continue
                            if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name or "Buff" in c.class_name:
                                self.expand_ability_component(gb, tb, root_nid, c, edge_label=f"常驻能力 ({ch.name})", scope="any", default_range_id=t_range, visited_pids=visited)

            # Token skills from character_table (e.g. sktok_wisdel_wward)
            seen_tok_skills: set[str] = set()
            for sk_entry in t_char.get("Skills") or []:
                tsid = sk_entry.get("SkillId")
                if not tsid or tsid in seen_tok_skills or tsid not in self.ctx.skills:
                    continue
                seen_tok_skills.add(tsid)
                sk_obj = self.ctx.skills[tsid]
                raw_levels = sk_obj.get("Levels") or []
                if not raw_levels:
                    continue
                top_lv = raw_levels[-1]
                sp_data = top_lv.get("SpData") or {}
                ts_name = top_lv.get("Name") or tsid
                ts_bb = top_lv.get("Blackboard") or {}
                ts_desc = strip_rich_tags(top_lv.get("Description"))
                for bk, bv in ts_bb.items():
                    if bv is None:
                        continue
                    v_str = str(int(bv)) if isinstance(bv, float) and bv.is_integer() else str(bv)
                    ts_desc = ts_desc.replace(f"{{{bk}}}", v_str).replace(f"{{{bk}:0%}}", f"{int(round(float(bv) * 100))}%")
                ts_range = self.register_range(top_lv.get("RangeId")) or t_range
                prefab_id = sk_entry.get("OverridePrefabKey") or top_lv.get("PrefabId") or tsid
                sb = self.ctx.skills_bundle
                sgo = sb.get_prefab_by_stem(prefab_id) if sb else None
                skill_comp = next((c for c in (sgo.components if sgo else []) if c.class_name in SKILL_CLASSES or c.class_name.endswith("Skill")), None)
                sk_class = skill_comp.class_name if skill_comp else "Skill"
                sf = skill_comp.fields if skill_comp else {}
                sp_type = SP_TYPE_LABEL.get(sp_data.get("SpType", 1), str(sp_data.get("SpType", "")))
                sk_type = SKILL_TYPE_LABEL.get(top_lv.get("SkillType", 0), str(top_lv.get("SkillType", "")))
                t_pins: list[dict[str, Any]] = [
                    {"label": "技力消耗", "value": str(sp_data.get("SpCost", 0))},
                    {"label": "初始技力", "value": str(sp_data.get("InitSp", 0))},
                ]
                for k, v in list((top_lv.get("Blackboard") or {}).items())[:5]:
                    t_pins.append({"label": k, "value": str(v)})
                sk_nid = gb.add_node(
                    kind="event",
                    title=f"召唤物技能：{ts_name}",
                    class_name=sk_class,
                    is_presentation=False,
                    summary=f"{sp_type} · {sk_type}" + (f" · {ts_desc}" if ts_desc else ""),
                    pins=t_pins,
                    range_id=ts_range,
                    raw=sf,
                )
                gb.add_edge(root_nid, sk_nid, edge_type="scope", label="召唤物技能")
                if sgo and sb:
                    sk_visited: set[int] = set()
                    if skill_comp:
                        sk_visited.add(skill_comp.path_id)
                    for c in sgo.components:
                        if c.path_id in sk_visited or c.class_name in SELECTOR_CLASSES:
                            continue
                        if c.class_name in ABILITY_BEHAVIOUR_CLASSES or is_presentation_component(c.class_name):
                            sk_visited.add(c.path_id)
                            self._expand_behaviour_component(gb, sb, sk_nid, c, scope="any", default_range_id=ts_range, visited_pids=sk_visited)
                        else:
                            self.expand_ability_component(gb, sb, sk_nid, c, edge_label="OnSkillStart", scope="any", default_range_id=ts_range, visited_pids=sk_visited)
                    for ch in sgo.children:
                        if ch.name == "Trigger" or any(c.class_name in SELECTOR_CLASSES for c in ch.components):
                            self.expand_selector_go(gb, sk_nid, ch, edge_label="技能触发条件", default_range_id=ts_range)
                        for c in ch.components:
                            if c.path_id in sk_visited or c.class_name in SELECTOR_CLASSES or is_presentation_component(c.class_name):
                                continue
                            if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name:
                                self.expand_ability_component(gb, sb, sk_nid, c, edge_label=f"子能力 ({ch.name})", scope="any", default_range_id=ts_range, visited_pids=sk_visited)

            token_graphs.append(gb.to_dict())
        return token_graphs

    # -------------------------------------------------------------------------
    # Step 8: Compile Overview Subgraph
    # -------------------------------------------------------------------------
    def compile_overview(self, meta: dict[str, Any], default_range_id: str | None) -> dict[str, Any]:
        gb = GraphBuilder(
            graph_id="overview",
            category="overview",
            label="干员总览",
            sublabel="全部入口与形态拓扑",
            skill_index=None,
        )
        root_nid = gb.add_node(
            kind="event",
            title=f"{meta['name']} · 落地初始化",
            class_name="Character",
            is_presentation=False,
            summary=f"{meta['profession']} / {meta['subProfessionId']} · {meta['rarity']}★ · {meta['description'][:60]}",
            range_id=default_range_id,
        )

        # Talents & Equips entry
        visible_talents = [t for t in meta["talents"] if not t.get("isHidden")]
        tal_summary = " / ".join(t["name"] for t in visible_talents)
        if meta["equips"]:
            tal_summary += " · 模组: " + ", ".join(e["typeName"] for e in meta["equips"])
        tal_nid = gb.add_node(
            kind="ability",
            title="特性、天赋与模组",
            class_name="Talent",
            is_presentation=False,
            summary=tal_summary or "查看干员特性与天赋详情",
            target_graph_id="talents",
        )
        gb.add_edge(root_nid, tal_nid, edge_type="scope", label="OnBorn 挂载")

        # Mode nodes
        mode_nids: dict[int, str] = {}
        for m_idx, mname in enumerate(self.mode_names):
            mnid = gb.add_node(
                kind="flow",
                title=f"形态 {m_idx}：{mname}",
                class_name="UnitMode",
                is_presentation=False,
                summary="默认普攻形态" if m_idx == 0 else f"技能/机制切换形态 UnitMode[{m_idx}]",
                range_id=default_range_id if m_idx == 0 else None,
                target_graph_id=f"mode_{m_idx}",
            )
            mode_nids[m_idx] = mnid
            if m_idx == 0:
                gb.add_edge(root_nid, mnid, edge_type="exec", label="初始形态")
            else:
                gb.add_edge(root_nid, mnid, edge_type="scope", label=f"备用形态 {m_idx}")

        # Skill nodes + links to switched modes
        for sk in meta["skills"]:
            sk_idx = sk["index"]
            top_lv = sk["levels"][-1] if sk["levels"] else {}
            snid = gb.add_node(
                kind="event",
                title=f"技能 {sk_idx + 1}：{sk['name']}",
                class_name="BasicSkill",
                is_presentation=False,
                summary=f"{sk['spType']} · {sk['skillType']} · SP {top_lv.get('spCost', 0)}",
                pins=[
                    {"label": "SP 消耗", "value": "{{skill.spCost}}", "bbKey": "spCost", "scope": "skill"},
                    {"label": "持续", "value": "{{skill.duration}}", "bbKey": "duration", "scope": "skill"},
                ],
                range_id=top_lv.get("rangeId"),
                target_graph_id=f"skill_{sk_idx}",
            )
            gb.add_edge(root_nid, snid, edge_type="scope", label=f"技能槽 {sk_idx + 1}")
            for m_idx in sorted(self.skill_mode_links.get(sk_idx, set())):
                if m_idx in mode_nids:
                    gb.add_edge(snid, mode_nids[m_idx], edge_type="modifier", label="切换形态")

        # Token nodes
        for tok in self.compiled_tokens:
            tid = tok["id"]
            tnid = gb.add_node(
                kind="ability",
                title=f"召唤物：{tok['name']}",
                class_name="Token",
                is_presentation=False,
                summary=f"查看召唤物 {tid} 的形态与能力",
                target_graph_id=f"token_{tid}",
                wiki_path="/unit/token-and-trap.html",
            )
            gb.add_edge(root_nid, tnid, edge_type="scope", label="关联召唤物")

        return gb.to_dict()

    # -------------------------------------------------------------------------
    # Step 9: Compile Buff Subgraphs (BFS up to MAX_BUFF_DEPTH)
    # -------------------------------------------------------------------------
    def compile_buff_subgraphs(self) -> dict[str, dict[str, Any]]:
        compiled: dict[str, dict[str, Any]] = {}
        processed: set[str] = set()

        while self.buff_queue:
            bkey, depth = self.buff_queue.popleft()
            if bkey in processed:
                continue
            processed.add(bkey)

            entry = self.buff_registry.get(bkey) or {"data": {}, "scope": "any", "bbPrefix": "", "templateKey": bkey}
            inline_data = entry["data"] or {}
            scope = entry["scope"]
            bb_prefix = entry["bbPrefix"]
            tkey = entry["templateKey"] or bkey

            # Merge BuffDB fallback if loadFromDB or empty inline data
            db_data = self.ctx.buff_db.get(bkey) or self.ctx.buff_db.get(tkey) or {}
            merged_data = inline_data if inline_data else db_data

            attrs, ab_flags, ab_immunes = extract_buff_attributes(merged_data, scope, bb_prefix)
            bb = extract_buff_blackboard(merged_data)
            life_time = merged_data.get("lifeTime", merged_data.get("LifeTime", -1))
            dur_key = merged_data.get("durationKey", merged_data.get("DurationKey", "")) or ""
            ov_raw = merged_data.get("overrideType", merged_data.get("OverrideType", 0))
            override_type = OVERRIDE_TYPE_MAP.get(ov_raw, str(ov_raw)) if isinstance(ov_raw, int) else str(ov_raw)

            # Decode BSON template
            tpl_doc = self.ctx.buff_bson.get(tkey) or self.ctx.buff_bson.get(bkey)
            gb = GraphBuilder(
                graph_id=f"buff_{re.sub(r'[^A-Za-z0-9_]', '_', bkey)}",
                category="overview",
                label=f"Buff：{bkey}",
            )
            event_count = 0
            budget = [MAX_ACTION_NODES_PER_BUFF]

            if tpl_doc and isinstance(tpl_doc.get("eventToActions"), dict):
                ev_map = tpl_doc["eventToActions"]
                for ev_name, act_list in ev_map.items():
                    if not isinstance(act_list, list) or not act_list:
                        continue
                    event_count += 1
                    ev_title = BUFF_EVENT_LABELS.get(ev_name, f"事件：{ev_name}")
                    ev_nid = gb.add_node(
                        kind="event",
                        title=ev_title,
                        class_name=ev_name,
                        is_presentation=False,
                        summary=f"Buff 生命周期事件 {ev_name} · 共 {len(act_list)} 个顶层动作",
                        wiki_path="/status/buff-system.html",
                    )
                    self.expand_action_list(
                        gb,
                        ev_nid,
                        act_list,
                        edge_label="触发",
                        scope=scope,
                        depth=0,
                        buff_depth=depth,
                        node_budget=budget,
                        buff_bb=bb,
                    )

            # If no BSON events exist, still provide a clean attribute/status/marker summary node so the buff subgraph is never empty!
            is_marker = event_count == 0 and not attrs and not ab_flags and not ab_immunes
            if not gb.nodes:
                desc_parts = []
                if attrs:
                    desc_parts.append("属性: " + ", ".join(attrs))
                if ab_flags:
                    desc_parts.append("异常: " + ", ".join(ab_flags))
                if ab_immunes:
                    desc_parts.append("免疫: " + ", ".join(ab_immunes))
                gb.add_node(
                    kind="buff",
                    title=f"标记 Buff：{bkey}" if is_marker else f"纯属性/状态 Buff：{bkey}",
                    class_name="BuffData",
                    is_presentation=False,
                    summary=" · ".join(desc_parts) if desc_parts else "标记 Buff（用于条件判定/状态标记，见右侧反查）",
                    buff_key=bkey,
                    raw=merged_data,
                )

            compiled[bkey] = {
                "buffKey": bkey,
                "templateKey": tkey,
                "title": f"Buff：{bkey}",
                "lifeTime": round(float(life_time), 3) if isinstance(life_time, (int, float)) else -1,
                "durationKey": dur_key,
                "overrideType": override_type,
                "attributes": attrs,
                "abnormalFlags": ab_flags,
                "abnormalImmunes": ab_immunes,
                "blackboard": bb,
                "eventCount": event_count,
                "isMarker": is_marker,
                "xrefCount": 0,
                "nodes": gb.nodes,
                "edges": gb.edges,
                "raw": clean_raw(
                    {
                        "buffKey": bkey,
                        "templateKey": tkey,
                        "overrideType": override_type,
                        "lifeTime": life_time,
                        "durationKey": dur_key,
                        "effectKey": (tpl_doc or {}).get("effectKey") or merged_data.get("overrideEffectKey", ""),
                        "onEventPriority": (tpl_doc or {}).get("onEventPriority", "DEFAULT"),
                    }
                ),
            }

        return compiled

    # -------------------------------------------------------------------------
    # Step 10: Build Bidirectional Buff Reverse-Lookup Index (buffXrefs)
    # -------------------------------------------------------------------------
    def _is_valid_buff_key(self, val: Any) -> bool:
        if not isinstance(val, str):
            return False
        s = val.strip()
        if not s or s in ("empty", "None", "null", "...", "NONE"):
            return False
        if s.startswith("PPtr(") or s.startswith("..."):
            return False
        return True

    def _synthesize_marker_buff_subgraph(self, bkey: str) -> dict[str, Any]:
        safe_id = re.sub(r"[^A-Za-z0-9_]", "_", bkey)
        return {
            "buffKey": bkey,
            "templateKey": bkey,
            "title": f"Buff：{bkey}",
            "lifeTime": -1,
            "durationKey": "",
            "overrideType": "DEFAULT",
            "attributes": [],
            "abnormalFlags": [],
            "abnormalImmunes": [],
            "blackboard": {},
            "eventCount": 0,
            "isMarker": True,
            "xrefCount": 0,
            "nodes": [
                {
                    "id": f"buff_{safe_id}_buf_1",
                    "kind": "buff",
                    "title": f"标记 Buff：{bkey}",
                    "className": "BuffData",
                    "isPresentation": False,
                    "summary": "标记 Buff（用于条件判定/状态标记，见右侧反查）",
                    "pins": [],
                    "rangeId": None,
                    "buffKey": bkey,
                    "targetGraphId": None,
                    "wikiPath": "/status/buff-system.html",
                    "raw": {"buffKey": bkey, "templateKey": bkey, "isMarker": True},
                }
            ],
            "edges": [],
            "raw": {"buffKey": bkey, "templateKey": bkey, "isMarker": True},
        }

    def build_buff_xrefs(
        self,
        graphs: list[dict[str, Any]],
        buff_subgraphs: dict[str, dict[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        """Scan all graphs and buffSubgraphs to build buffXrefs[buffKey] -> apply/check/remove."""
        ACTION_CHILD_LIST_FIELDS = {
            "_conditionNode",
            "_conditionsNode",
            "_conditionNodes",
            "_succeedNodes",
            "_failNodes",
            "_loopBody",
            "_nodes",
            "_actions",
            "_subNodes",
            "_actionNodes",
            "_onHitActions",
        }

        REMOVE_CLASS_HINTS = (
            "RemoveBuff",
            "FinishBuff",
            "FinishDerivedBuff",
            "FinishCardBuff",
            "FinishTokenCardBuff",
            "ClearBuff",
            "ReduceBuffStack",
            "ConsumeBuff",
            "DetachBuff",
        )
        APPLY_ACTION_HINTS = (
            "CreateBuff",
            "CreateCardBuff",
            "CreateDeckBuff",
            "CreateDeckCardBuff",
            "AddBuff",
            "ApplyBuff",
            "AttachBuff",
            "AttachAsDerivedBuff",
        )
        CHECK_OVERRIDE_CLASSES = (
            "AddBuffBlackboard",
            "AssignBuffBlackboard",
            "AssignBuffStackCntToBlackboard",
            "ResetBuffAbilityAtkScaleWithBuffCnt",
        )
        CHECK_CLASS_HINTS = (
            "CheckContainsBuff",
            "CheckContainsDerviedBuff",
            "CheckContainsDerivedBuff",
            "CheckTriggerableBuff",
            "CheckBuff",
            "ContainsBuff",
            "HasBuff",
            "GetBuffStack",
            "SwitchByBuff",
            "FilterBuff",
            "BuffToggleChecker",
            "BuffTrigger",
            "TriggerBuff",
            "FilterByBlackboardValue",
            "FilterTarget",
            "SecondaryFilterAdvancedSelector",
            "AdvancedSelectorWithTagAndBuffKey",
            "AdvancedSelectorWithBuffStackcount",
            "NecromancerUpgradeTokenSelector",
            "TargetValidator",
            "CardIconWithNumPluginTalent",
        )
        APPLY_INLINE_LIST_FIELDS = (
            "_buffs",
            "_activeBuffs",
            "_passiveBuffs",
            "_unmanagedBuffsWhenToggleOn",
            "_buffsWhenToggleOff",
            "_buffsToToken",
            "_buffsToExistToken",
            "_projectileBuffs",
            "_buffDataList",
            "_buffData",
            "_extraBuffsInTheEnd",
        )
        BUFF_KEY_STR_FIELDS = (
            "_buffKey",
            "_targetBuffKey",
            "_derviedBuffKey",
            "_derivedBuffKey",
            "_stackBuffKey",
            "_cardBuffKey",
            "_filterStackedDeckBuffKey",
        )
        BUFF_KEY_LIST_FIELDS = (
            "_buffKeys",
            "excludedBuffKeys",
            "_excludedBuffKeys",
        )

        # (role, locationType, locationId, nodeId, bk) -> item
        xrefs_by_key: dict[str, list[dict[str, Any]]] = {}
        seen_keys: set[tuple[str, str, str, str, str]] = set()

        def emit(
            bk: str,
            role: str,
            loc_type: str,
            loc_id: str,
            loc_label: str,
            node_id: str,
            node_title: str,
            node_class: str,
            detail: str,
        ) -> None:
            if not self._is_valid_buff_key(bk):
                return
            dedup = (role, loc_type, loc_id, node_id, bk)
            if dedup in seen_keys:
                return
            seen_keys.add(dedup)
            xrefs_by_key.setdefault(bk, []).append(
                {
                    "role": role,
                    "locationType": loc_type,
                    "locationId": loc_id,
                    "locationLabel": loc_label,
                    "nodeId": node_id,
                    "nodeTitle": node_title,
                    "nodeClassName": node_class,
                    "detail": detail,
                }
            )

        def extract_inline_buff_keys(obj: Any, depth: int = 0) -> list[str]:
            """Extract buffKeys from inline BuffData dicts/lists inside an ability/action raw dict."""
            if depth > 3 or not isinstance(obj, dict):
                return []
            found: list[str] = []
            if isinstance(obj.get("_buff"), dict):
                b = obj["_buff"]
                bk = b.get("buffKey") or b.get("BuffKey") or b.get("templateKey")
                if self._is_valid_buff_key(bk):
                    found.append(bk)
            if isinstance(obj.get("_deckBuff"), dict) and isinstance(obj["_deckBuff"].get("buff"), dict):
                b = obj["_deckBuff"]["buff"]
                bk = b.get("buffKey") or b.get("templateKey")
                if self._is_valid_buff_key(bk):
                    found.append(bk)
            if isinstance(obj.get("_deckBuffs"), list):
                for db in obj["_deckBuffs"]:
                    if isinstance(db, dict) and isinstance(db.get("buff"), dict):
                        b = db["buff"]
                        bk = b.get("buffKey") or b.get("templateKey")
                        if self._is_valid_buff_key(bk):
                            found.append(bk)
            for lf in APPLY_INLINE_LIST_FIELDS:
                val = obj.get(lf)
                if isinstance(val, list):
                    for item in val:
                        if isinstance(item, dict):
                            bk = item.get("buffKey") or item.get("BuffKey") or item.get("templateKey")
                            if self._is_valid_buff_key(bk):
                                found.append(bk)
            if isinstance(obj.get("_actionController"), dict):
                found.extend(extract_inline_buff_keys(obj["_actionController"], depth + 1))
            return found

        def extract_ref_buff_keys(obj: Any, depth: int = 0) -> list[tuple[str, str]]:
            """Extract (field_name, buffKey) from own fields and nested component dicts (excluding child action trees)."""
            if depth > 3 or not isinstance(obj, dict):
                return []
            out: list[tuple[str, str]] = []
            for k, v in obj.items():
                if k in ACTION_CHILD_LIST_FIELDS or k in APPLY_INLINE_LIST_FIELDS or k in ("_buff", "_deckBuff", "_deckBuffs"):
                    continue
                if k in BUFF_KEY_STR_FIELDS and self._is_valid_buff_key(v):
                    out.append((k, v.strip()))
                elif k in BUFF_KEY_LIST_FIELDS and isinstance(v, list):
                    for item in v:
                        if self._is_valid_buff_key(item):
                            out.append((k, item.strip()))
                elif isinstance(v, dict):
                    out.extend(extract_ref_buff_keys(v, depth + 1))
            return out

        def scan_container(
            loc_type: str,
            loc_id: str,
            loc_label: str,
            nodes: list[dict[str, Any]],
            edges: list[dict[str, Any]],
        ) -> None:
            node_by_id = {n["id"]: n for n in nodes}
            # Build parent lookup (first incoming edge)
            parent_of: dict[str, tuple[dict[str, Any], str]] = {}
            for e in edges:
                tgt_id = e.get("target")
                src_id = e.get("source")
                if tgt_id and src_id and tgt_id not in parent_of and src_id in node_by_id:
                    parent_of[tgt_id] = (node_by_id[src_id], e.get("label") or "")

            # Track inline BuffData nodes already attributed to their parent node so we don't duplicate
            # when scanning the parent's raw _buffs list.
            parent_emitted_buffs: set[tuple[str, str]] = set()

            # Pass 1: Explicit BuffData nodes in graphs (Rule A1)
            for n in nodes:
                nid = n["id"]
                kind = n.get("kind", "")
                cname = n.get("className", "")
                bk = n.get("buffKey")
                # Skip synthetic self-summary node inside buffSubgraphs[bk]
                if loc_type == "buff" and cname == "BuffData" and bk == loc_id:
                    continue
                if kind == "buff" and cname == "BuffData" and self._is_valid_buff_key(bk):
                    p_info = parent_of.get(nid)
                    if p_info:
                        p_node, elbl = p_info
                        gp_info = parent_of.get(p_node["id"])
                        chain = f"{gp_info[0]['title']} → {p_node['title']}" if gp_info else p_node["title"]
                        elbl_part = f"（{elbl}）" if elbl else ""
                        emit(
                            bk=bk,
                            role="apply",
                            loc_type=loc_type,
                            loc_id=loc_id,
                            loc_label=loc_label,
                            node_id=p_node["id"],
                            node_title=p_node["title"],
                            node_class=p_node.get("className", ""),
                            detail=f"{chain}{elbl_part}施加 {bk}",
                        )
                        parent_emitted_buffs.add((p_node["id"], bk))
                        # Also record under raw.buffKey if disambiguated (e.g. logos_e_002_t_1 -> logos_t_1)
                        raw_bk = (n.get("raw") or {}).get("buffKey")
                        if self._is_valid_buff_key(raw_bk) and raw_bk != bk:
                            parent_emitted_buffs.add((p_node["id"], raw_bk))
                    else:
                        emit(
                            bk=bk,
                            role="apply",
                            loc_type=loc_type,
                            loc_id=loc_id,
                            loc_label=loc_label,
                            node_id=nid,
                            node_title=n["title"],
                            node_class=cname,
                            detail=f"挂载 Buff {bk}",
                        )

            # Pass 2: ActionNodes, Ability/Behaviour nodes, Selectors/Validators/Checkers
            for n in nodes:
                nid = n["id"]
                kind = n.get("kind", "")
                cname = n.get("className", "")
                ntitle = n.get("title", "")
                raw = n.get("raw") or {}
                bk_field = n.get("buffKey")

                if cname == "BuffData":
                    continue

                is_remove_cls = any(h in cname for h in REMOVE_CLASS_HINTS)
                is_check_override = cname in CHECK_OVERRIDE_CLASSES
                is_apply_action = (not is_check_override) and any(h in cname for h in APPLY_ACTION_HINTS)
                is_check_cls = is_check_override or any(h in cname for h in CHECK_CLASS_HINTS) or kind == "selector"

                # 2a. Remove actions
                if is_remove_cls:
                    rem_keys: list[str] = []
                    if self._is_valid_buff_key(bk_field):
                        rem_keys.append(bk_field)
                    for _, k in extract_ref_buff_keys(raw):
                        if k not in rem_keys:
                            rem_keys.append(k)
                    for rk in rem_keys:
                        verb = "消耗/削减层数" if ("Reduce" in cname or "Consume" in cname) else "移除/结束"
                        emit(
                            bk=rk,
                            role="remove",
                            loc_type=loc_type,
                            loc_id=loc_id,
                            loc_label=loc_label,
                            node_id=nid,
                            node_title=ntitle,
                            node_class=cname,
                            detail=f"{verb} Buff {rk} ({cname})",
                        )
                    continue

                # 2b. Apply inline buffs (ActionNodes like CreateBuff / EmitProjectile / AOEDamage, or Abilities/Behaviours with unexpanded inline buffs)
                inline_bks = extract_inline_buff_keys(raw)
                if is_apply_action:
                    if self._is_valid_buff_key(bk_field) and bk_field not in inline_bks:
                        inline_bks.append(bk_field)
                    for _, k in extract_ref_buff_keys(raw):
                        if k not in inline_bks:
                            inline_bks.append(k)
                for abk in inline_bks:
                    if (nid, abk) in parent_emitted_buffs:
                        continue
                    # Disambiguate if node.buffKey matches a disambiguated key for the same buff
                    target_bk = bk_field if (is_apply_action and self._is_valid_buff_key(bk_field) and bk_field in buff_subgraphs) else abk
                    if (nid, target_bk) in parent_emitted_buffs:
                        continue
                    det_str = (
                        f"创建并施加 Buff {target_bk} ({cname})"
                        if ntitle.startswith("施加 Buff：")
                        else f"{ntitle} 施加 {target_bk} ({cname})"
                    )
                    emit(
                        bk=target_bk,
                        role="apply",
                        loc_type=loc_type,
                        loc_id=loc_id,
                        loc_label=loc_label,
                        node_id=nid,
                        node_title=ntitle,
                        node_class=cname,
                        detail=det_str,
                    )

                # 2c. Check / Read / Filter / Trigger references
                ref_pairs = extract_ref_buff_keys(raw)
                if not is_apply_action and ref_pairs:
                    for field_name, cbk in ref_pairs:
                        if field_name in ("excludedBuffKeys", "_excludedBuffKeys"):
                            det = f"排除持有 {cbk} 的目标 ({cname})"
                        elif "TriggerBuff" in cname:
                            det = f"触发 Buff {cbk} ({cname})"
                        elif "StackCnt" in cname or "BuffCnt" in cname or field_name == "_stackBuffKey":
                            det = f"读取 {cbk} 叠加层数 ({cname})"
                        elif "Blackboard" in cname:
                            det = f"读取/修改 {cbk} 黑板参数 ({cname})"
                        elif "Validator" in cname or "Selector" in cname or "ToggleChecker" in cname or kind == "selector":
                            det = f"按 Buff {cbk} 过滤/校验目标 ({cname})"
                        elif is_check_cls:
                            det = f"判定目标持有 {cbk} ({cname})"
                        else:
                            det = f"引用/判定 Buff {cbk} ({cname})"
                        emit(
                            bk=cbk,
                            role="check",
                            loc_type=loc_type,
                            loc_id=loc_id,
                            loc_label=loc_label,
                            node_id=nid,
                            node_title=ntitle,
                            node_class=cname,
                            detail=det,
                        )

        # Scan all graphs
        for g in graphs:
            scan_container("graph", g["id"], g["label"], g.get("nodes") or [], g.get("edges") or [])

        # Scan all compiled buff subgraphs
        for bk, bg in list(buff_subgraphs.items()):
            scan_container("buff", bk, bg["title"], bg.get("nodes") or [], bg.get("edges") or [])

        # Auto-populate buffSubgraphs for any referenced buffKey not yet present (e.g. marker buffs)
        missing_keys = [bk for bk in sorted(xrefs_by_key) if bk not in buff_subgraphs]
        newly_compiled: list[str] = []
        for bk in missing_keys:
            if self.ctx.buff_bson.get(bk) or self.ctx.buff_db.get(bk):
                self.register_buff(bk, None, scope="any", template_key=bk, depth=MAX_BUFF_DEPTH)
                newly_compiled.append(bk)
            else:
                buff_subgraphs[bk] = self._synthesize_marker_buff_subgraph(bk)

        if newly_compiled:
            extra_compiled = self.compile_buff_subgraphs()
            for bk, bg in extra_compiled.items():
                if bk not in buff_subgraphs:
                    buff_subgraphs[bk] = bg
                    scan_container("buff", bk, bg["title"], bg.get("nodes") or [], bg.get("edges") or [])
            # Ensure any keys discovered inside newly_compiled also exist in buff_subgraphs
            for bk in sorted(xrefs_by_key):
                if bk not in buff_subgraphs:
                    buff_subgraphs[bk] = self._synthesize_marker_buff_subgraph(bk)

        # Sort xrefs deterministically (apply -> check -> remove) and sync isMarker & xrefCount onto buffSubgraphs
        role_order = {"apply": 0, "check": 1, "remove": 2}
        loc_order = {"graph": 0, "buff": 1}
        sorted_xrefs: dict[str, list[dict[str, Any]]] = {}
        for bk in sorted(xrefs_by_key):
            items = sorted(
                xrefs_by_key[bk],
                key=lambda x: (role_order.get(x["role"], 9), loc_order.get(x["locationType"], 9), x["locationId"], x["nodeId"]),
            )
            sorted_xrefs[bk] = items

        for bk, bg in buff_subgraphs.items():
            bg["isMarker"] = bool(
                bg.get("eventCount", 0) == 0
                and not bg.get("attributes")
                and not bg.get("abnormalFlags")
                and not bg.get("abnormalImmunes")
            )
            bg["xrefCount"] = len(sorted_xrefs.get(bk, []))

        return sorted_xrefs

    # -------------------------------------------------------------------------
    # Top-Level Compile Orchestration
    # -------------------------------------------------------------------------
    def compile(self) -> dict[str, Any]:
        meta = self.build_meta()
        default_range_id = None
        if self.char_data.get("Phases"):
            default_range_id = self.register_range(self.char_data["Phases"][-1].get("RangeId"))

        char_bundle = self.ctx.load_char_bundle(self.char_id)
        root_go = char_bundle.get_first_root() if char_bundle else None

        mode_graphs: list[dict[str, Any]] = []
        talents_graph: dict[str, Any] | None = None
        if char_bundle and root_go:
            mode_graphs = self.compile_modes(char_bundle, root_go, default_range_id)
            talents_graph = self.compile_talents(char_bundle, root_go, meta, default_range_id)
        else:
            # Fallback empty talents graph if charpack missing
            talents_graph = GraphBuilder("talents", "talent", "特性与天赋", "无 charpack 预制体").to_dict()

        skill_graphs = self.compile_skills(meta, default_range_id)
        token_graphs = self.compile_tokens()
        overview_graph = self.compile_overview(meta, default_range_id)
        buff_subgraphs = self.compile_buff_subgraphs()

        # Build ranges dict matching SCHEMA.md: { rangeId: [{row, col}, ...] }
        ranges_out: dict[str, list[dict[str, int]]] = {}
        for rid in sorted(self.used_range_ids):
            r_obj = self.ctx.ranges.get(rid)
            if r_obj and isinstance(r_obj.get("grids"), list):
                ranges_out[rid] = [{"row": int(g["row"]), "col": int(g["col"])} for g in r_obj["grids"]]

        # Clean internal helper fields from meta before emitting (keep schema crisp!)
        meta_clean = dict(meta)
        meta_clean["talents"] = [
            {
                "index": t["index"],
                "name": t["name"],
                "isHidden": bool(t.get("isHidden", False)),
                "candidates": [
                    {
                        "phase": c["phase"],
                        "potential": c["potential"],
                        "description": c["description"],
                        "bb": c["bb"],
                    }
                    for c in t["candidates"]
                ],
            }
            for t in meta["talents"]
        ]
        meta_clean["skills"] = [
            {
                "index": s["index"],
                "id": s["id"],
                "name": s["name"],
                "iconId": s["iconId"],
                "spType": s["spType"],
                "skillType": s["skillType"],
                "levels": s["levels"],
            }
            for s in meta["skills"]
        ]
        meta_clean["equips"] = [
            {
                "id": e["id"],
                "name": e["name"],
                "typeName": e["typeName"],
                "stages": [
                    {
                        "stage": st["stage"],
                        "traitOverride": st["traitOverride"],
                        "talentOverrides": [
                            {
                                "talentIndex": to["talentIndex"],
                                "name": to.get("name", ""),
                                "description": to["description"],
                                "bb": to["bb"],
                            }
                            for to in st["talentOverrides"]
                        ],
                        "bb": st["bb"],
                    }
                    for st in e["stages"]
                ],
            }
            for e in meta["equips"]
        ]

        graphs = [overview_graph] + mode_graphs + ([talents_graph] if talents_graph else []) + skill_graphs + token_graphs
        valid_graph_ids = {g["id"] for g in graphs}
        for g in graphs:
            for n in g["nodes"]:
                if n.get("targetGraphId") and n["targetGraphId"] not in valid_graph_ids:
                    n["targetGraphId"] = None
        for b in buff_subgraphs.values():
            for n in b.get("nodes") or []:
                if n.get("targetGraphId") and n["targetGraphId"] not in valid_graph_ids:
                    n["targetGraphId"] = None
        buff_xrefs = self.build_buff_xrefs(graphs, buff_subgraphs)

        return {
            "meta": meta_clean,
            "ranges": ranges_out,
            "graphs": graphs,
            "buffSubgraphs": buff_subgraphs,
            "buffXrefs": buff_xrefs,
        }


# =============================================================================
# CLI Entrypoint
# =============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(description="Compile Arknights operator blueprint IR JSONs.")
    parser.add_argument("--chars", nargs="*", help="List of character IDs to compile (default: Phase 1 7 operators).")
    parser.add_argument("--all", action="store_true", help="Compile all playable char_* operators in character_table.")
    parser.add_argument("--out-dir", type=Path, default=OUT_DATA_DIR, help="Output data directory.")
    args = parser.parse_args()

    ctx = DataContext()

    if args.all:
        char_ids = sorted(
            cid
            for cid, c in ctx.characters.items()
            if cid.startswith("char_")
            and (not c.get("IsNotObtainable", False) or cid in ("char_1001_amiya2", "char_1037_amiya3"))
            and (c.get("Phases") or [])
        )
    elif args.chars:
        char_ids = args.chars
    else:
        char_ids = list(PHASE1_CHARS)

    ops_dir = args.out_dir / "operators"
    ops_dir.mkdir(parents=True, exist_ok=True)

    index_ops: list[dict[str, Any]] = []
    t_start = time.time()

    for cid in char_ids:
        if cid not in ctx.characters:
            print(f"[WARN] Unknown character ID: {cid}", file=sys.stderr)
            continue
        t0 = time.time()
        compiler = OperatorCompiler(ctx, cid)
        bp = compiler.compile()
        out_path = ops_dir / f"{cid}.json"
        out_path.write_text(json.dumps(bp, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        total_nodes = sum(len(g["nodes"]) for g in bp["graphs"])
        total_edges = sum(len(g["edges"]) for g in bp["graphs"])
        buff_nodes = sum(len(b["nodes"]) for b in bp["buffSubgraphs"].values())
        buff_edges = sum(len(b["edges"]) for b in bp["buffSubgraphs"].values())
        m = bp["meta"]
        index_ops.append(
            {
                "id": m["id"],
                "name": m["name"],
                "appellation": m["appellation"],
                "profession": m["profession"],
                "subProfessionId": m["subProfessionId"],
                "rarity": m["rarity"],
                "skills": [{"id": s["id"], "name": s["name"]} for s in m["skills"]],
                "equips": [{"id": e["id"], "name": e["name"], "typeName": e["typeName"]} for e in m["equips"]],
                "tokens": [t["id"] for t in m["tokens"]],
                "nodeCount": total_nodes,
                "buffCount": len(bp["buffSubgraphs"]),
            }
        )
        print(
            f"[OK] {cid} ({m['name']}): {len(bp['graphs'])} graphs, "
            f"{total_nodes} nodes / {total_edges} edges, "
            f"{len(bp['buffSubgraphs'])} buffs ({buff_nodes} nodes / {buff_edges} edges), "
            f"{len(m['tokens'])} tokens, {len(bp['ranges'])} ranges ({time.time() - t0:.2f}s)"
        )

    index_doc = {
        "version": ctx.version,
        "operators": index_ops,
    }
    (args.out_dir / "index.json").write_text(json.dumps(index_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DONE] Compiled {len(index_ops)} operators in {time.time() - t_start:.2f}s -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
