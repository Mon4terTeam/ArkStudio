"""Layer 4 Pure-Rune Authoring Catalog & Unified Official Crisis Contracts (RecalRune + CC v1 + CC v2).

- Layer 4 Authoring Catalog (``load_affixes_catalog``): 21 universal guided templates + all 83
  official ``RuneManager`` keys.
- Stage-Bound Crisis Contract Board (``get_crisis_stages`` / ``compile_crisis_contracts``):
  all 56 runnable official Crisis Contract stages in 2.8.01 — 8 RecalRune stages decoded live
  from ``crisis_v2_table.recalRuneData`` (164 contracts) + 30 historical CC v1 stages (Beta + #0–#12,
  1,026 contracts) + 18 historical CC v2 stages (#1 浊燃–#5 涤墨, 618 contracts).

100% pure ``RuneManager`` (``PackedRuneData`` / ``RuneData``) — strictly ZERO Roguelike
(``roguelike_topic_table``) entries so the Affix Layer stays completely orthogonal to a
future Roguelike outer layer.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
import re
import threading
from typing import Any

from map_editor._paths import ensure_sys_paths
from map_editor.catalogs.crisis_catalog import load_historical_crisis_stages

ensure_sys_paths()

from arkbattle._runtime_bridge import (  # noqa: E402
    TableReader,
    client_source,
    material_directory,
)
from arkbattle.catalog import clean_desc  # noqa: E402
from arkbattle.client_tables import STATE, open_client_objects  # noqa: E402
from arkbattle.rune_packages import (  # noqa: E402
    MAP_AFFECTING_RUNE_KEYS,
    OFFICIAL_RUNE_KEYS,
    canonicalize_rune_key,
    normalize_rune_packages,
    normalize_rune_selector,
)
from arkstudio.core.client_version import BINARY_PATH, METADATA_PATH  # noqa: E402
from arkstudio.materials.formats.il2cpp_metadata import extract_table_declarations  # noqa: E402
from arkstudio.materials.formats.table_schema import TableSchema  # noqa: E402

_EXTRA_TAG_RE = re.compile(r"</?color(?:=[^>]*)?>|</?[bi]>", re.IGNORECASE)

_CATALOG_LOCK = threading.RLock()
_CATALOG_CACHE: dict[str, Any] | None = None
_CRISIS_STAGES_CACHE: list[dict[str, Any]] | None = None
_EXTRA_SCHEMA_CACHE: TableSchema | None = None
_CHALLENGE_DESC_CACHE: dict[str, str] | None = None
_CHALLENGE_PREFIX_RE = re.compile(r"附加条件[：:]\s*([\s\S]+)$")


def clean_float(val: float) -> float:
    """Strip IEEE-754 float32->float64 unpacking noise (e.g. ``1.2000000476837158`` -> ``1.2``)."""
    f = float(val)
    r4 = round(f, 4)
    if abs(f - r4) < 1e-6:
        return r4
    r6 = round(f, 6)
    if abs(f - r6) < 1e-7:
        return r6
    return f


def clean_affix_text(text: str | None, blackboard: Any = None) -> str:
    """Strip Arknights rich-text tags (preserving ``<敌方名称>``) and interpolate blackboard placeholders."""
    if not text:
        return ""
    stripped = _EXTRA_TAG_RE.sub("", str(text)).replace("\r\n", "\n").replace("\r", "\n")
    return clean_desc(stripped, blackboard).strip()


def blackboard_list_to_dict(bb: Any) -> dict[str, float | str]:
    """Convert FlatBuffers/JSON blackboard list (or dict) into clean ``dict[str, float | str]``."""
    out: dict[str, float | str] = {}
    if isinstance(bb, Mapping):
        for k, v in bb.items():
            ks = str(k or "").strip()
            if not ks or v is None:
                continue
            if isinstance(v, str):
                out[ks] = v
            elif isinstance(v, bool):
                out[ks] = 1.0 if v else 0.0
            elif isinstance(v, (int, float)):
                out[ks] = clean_float(v)
        return out
    if isinstance(bb, Sequence) and not isinstance(bb, (str, bytes)):
        for row in bb:
            if not isinstance(row, Mapping):
                continue
            ks = str(row.get("key") or row.get("Key") or "").strip()
            if not ks or ks in out:
                continue
            vstr = row.get("valueStr") if "valueStr" in row else row.get("ValueStr")
            if isinstance(vstr, str) and vstr != "":
                out[ks] = vstr
            else:
                vnum = row.get("value") if "value" in row else row.get("Value", 0.0)
                out[ks] = clean_float(float(vnum or 0.0))
    return out


def compact_selector(raw_sel: Any) -> dict[str, Any]:
    """Extract only active/meaningful fields from an official FlatBuffers ``RuneData.Selector``."""
    if not isinstance(raw_sel, Mapping):
        return {}
    # Omit default neutral mask values when they carry no restriction, while keeping
    # explicit profession/buildable/height/side restrictions cleanly.
    cleaned = normalize_rune_selector(raw_sel)
    out: dict[str, Any] = {}
    for k, v in cleaned.items():
        if k == "playerSideMask" and v == 0:
            continue
        if k == "mapLayerMask" and v == 0:
            continue
        if k == "sideType" and v == 7:
            continue
        if k == "heightTypeMask" and v == 3:
            continue
        if k == "professionMask" and v == 0:
            continue
        if k == "buildableMask" and v == 0:
            continue
        out[k] = v
    return out


def _p(key: str, typ: str, label: str, default: float | str) -> dict[str, Any]:
    return {"key": key, "type": typ, "label": label, "default": default}


# Complete metadata for all 83 official RuneManager keys (1-to-1 with OFFICIAL_RUNE_KEYS).
_RUNE_KEY_SPECS: tuple[tuple[str, str, str, str, tuple[dict[str, Any], ...]], ...] = (
    # ---- Enemy (20) ----
    (
        "enemy_attribute_mul",
        "敌方属性倍率",
        "enemy",
        "按乘算倍率缩放敌方属性（生命/攻击/防御/法抗/移速/攻速等），可按 enemy 或选择器筛选。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("max_hp", "number", "生命倍率", 1.5),
            _p("atk", "number", "攻击倍率", 1.3),
            _p("def", "number", "防御倍率", 1.0),
            _p("move_speed", "number", "移速倍率", 1.0),
        ),
    ),
    (
        "enemy_attribute_additive_mul",
        "敌方属性加算倍率",
        "enemy",
        "按加算百分比增益调整敌方属性（如 +1.0 表示生命值 +100%），多个同类词条直接相加。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("max_hp", "number", "生命增幅", 0.5),
            _p("atk", "number", "攻击增幅", 0.25),
            _p("def", "number", "防御增幅", 0.0),
        ),
    ),
    (
        "enemy_attribute_add",
        "敌方属性加值",
        "enemy",
        "直接为敌方属性增加固定数值（法抗/攻击速度/防御/移动速度/生命等）。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("magic_resistance", "number", "法术抗性+", 20.0),
            _p("attack_speed", "number", "攻击速度+", 20.0),
            _p("def", "number", "防御力+", 200.0),
            _p("move_speed", "number", "移速+", 0.2),
        ),
    ),
    (
        "enemy_abnormal_immune",
        "敌方异常状态免疫",
        "enemy",
        "使敌方获得指定异常状态免疫（stun/frozen/sleeping/silence/levitate 等，填 1 启用）。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("stun", "number", "晕眩免疫", 1.0),
            _p("frozen", "number", "冻结免疫", 1.0),
            _p("sleeping", "number", "沉睡免疫", 1.0),
        ),
    ),
    (
        "enemy_attackradius_mul",
        "敌方攻击范围倍率",
        "enemy",
        "按倍率缩放敌方远程攻击半径（scale）。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("scale", "number", "范围倍率", 1.3),
        ),
    ),
    (
        "enemy_weight_add",
        "敌方重量加值",
        "enemy",
        "增加或减少敌方的重量等级（value）。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("value", "number", "重量增减", 1.0),
        ),
    ),
    (
        "enemy_talent_blackb_mul",
        "敌方天赋参数倍率",
        "enemy",
        "按倍率缩放指定敌方天赋的黑板数值参数。",
        (
            _p("enemy", "string", "指定敌人ID", ""),
            _p("talent", "string", "天赋键(可选)", ""),
        ),
    ),
    (
        "enemy_talent_blackb_add",
        "敌方天赋参数加值",
        "enemy",
        "向指定敌方天赋的黑板数值参数增减固定值。",
        (
            _p("enemy", "string", "指定敌人ID", ""),
            _p("talent", "string", "天赋键(可选)", ""),
        ),
    ),
    (
        "enemy_talent_blackb_max",
        "敌方天赋参数下限",
        "enemy",
        "将敌方天赋黑板中的指定数值提升至不低于给定值。",
        (
            _p("enemy", "string", "指定敌人ID", ""),
            _p("talent", "string", "天赋键(可选)", ""),
        ),
    ),
    (
        "enemy_life_reduce_add",
        "敌方扣血量增减",
        "enemy",
        "修改敌方进入蓝门时扣除的目标生命值（value）。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("value", "number", "扣血量变化", 1.0),
        ),
    ),
    (
        "enemy_dynamic_ability_new",
        "敌方附加动态能力",
        "enemy",
        "为敌方挂载官方动态能力（如隐匿/反伤/护盾等预制体 key）。",
        (
            _p("key", "string", "能力Prefab键", ""),
            _p("enemy", "string", "指定敌人ID(可选)", ""),
        ),
    ),
    (
        "enemy_skin_add",
        "敌方附加外观皮肤",
        "enemy",
        "为指定敌人附加 Spine 皮肤名称（skin）。",
        (
            _p("enemy", "string", "指定敌人ID", ""),
            _p("skin", "string", "皮肤名称", ""),
        ),
    ),
    (
        "enemy_skill_radius_mul",
        "敌方技能范围倍率",
        "enemy",
        "按倍率缩放敌方指定技能的作用半径。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("skill", "string", "技能名(可选)", ""),
            _p("scale", "number", "范围倍率", 1.3),
        ),
    ),
    (
        "enemy_skill_cd_mul",
        "敌方技能冷却倍率",
        "enemy",
        "按倍率缩放敌方技能冷却时间（<1 加快施放频率）。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("skill", "string", "技能名(可选)", ""),
            _p("scale", "number", "冷却倍率", 0.7),
        ),
    ),
    (
        "enemy_skill_sp_cost_add",
        "敌方技能技力消耗增减",
        "enemy",
        "增减敌方技能所需技力消耗。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("skill", "string", "技能名(可选)", ""),
            _p("value", "number", "消耗变化", -2.0),
        ),
    ),
    (
        "enemy_skill_sp_max_init_add",
        "敌方技能初始技力增减",
        "enemy",
        "修改敌方技能初始技力或上限偏移。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("skill", "string", "技能名(可选)", ""),
            _p("value", "number", "技力变化", 5.0),
        ),
    ),
    (
        "enemy_skill_init_cd_mul",
        "敌方技能初动冷却倍率",
        "enemy",
        "按倍率缩放敌方技能首次释放前的初始冷却时间。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("skill", "string", "技能名(可选)", ""),
            _p("scale", "number", "初动倍率", 0.5),
        ),
    ),
    (
        "enemy_skill_init_cd_add",
        "敌方技能初动冷却加值",
        "enemy",
        "直接增减敌方技能首次释放前的初始冷却时间（秒）。",
        (
            _p("enemy", "string", "指定敌人ID(可选)", ""),
            _p("skill", "string", "技能名(可选)", ""),
            _p("value", "number", "初动增减(秒)", -5.0),
        ),
    ),
    (
        "enemy_skill_blackb_mul",
        "敌方技能黑板倍率",
        "enemy",
        "按倍率缩放敌方技能黑板中的数值参数。",
        (
            _p("enemy", "string", "指定敌人ID", ""),
            _p("skill", "string", "技能名", ""),
        ),
    ),
    (
        "enemy_skill_blackb_add",
        "敌方技能黑板加值",
        "enemy",
        "向敌方技能黑板中的数值参数增减固定值。",
        (
            _p("enemy", "string", "指定敌人ID", ""),
            _p("skill", "string", "技能名", ""),
        ),
    ),
    # ---- Ally / Character / Card / Deck (26) ----
    (
        "char_attribute_mul",
        "我方属性倍率",
        "ally",
        "按乘算倍率调整我方干员/召唤物属性（atk/max_hp/def/attack_speed 等）。",
        (
            _p("atk", "number", "攻击倍率", 0.8),
            _p("max_hp", "number", "生命倍率", 0.8),
            _p("def", "number", "防御倍率", 1.0),
        ),
    ),
    (
        "char_attribute_additive_mul",
        "我方属性加算倍率",
        "ally",
        "按加算百分比增益调整我方单位属性（如 -0.25 表示攻击力 -25%）。",
        (
            _p("atk", "number", "攻击增幅", -0.25),
            _p("max_hp", "number", "生命增幅", -0.25),
        ),
    ),
    (
        "char_attribute_add",
        "我方属性加值",
        "ally",
        "直接增减我方单位属性固定值（攻速/防御/法抗/生命/攻击等）。",
        (
            _p("attack_speed", "number", "攻速变化", -20.0),
            _p("max_hp", "number", "生命变化", 0.0),
            _p("atk", "number", "攻击变化", 0.0),
        ),
    ),
    (
        "char_cost_mul",
        "我方部署费用倍率",
        "ally",
        "按倍率缩放符合选择器条件的我方干员部署费用（如 scale=2 费用翻倍）。",
        (_p("scale", "number", "费用倍率", 2.0),),
    ),
    (
        "char_cost_add",
        "我方部署费用加值",
        "ally",
        "直接增减符合选择器条件的我方干员部署费用（value）。",
        (_p("value", "number", "费用增减", 5.0),),
    ),
    (
        "char_respawntime_mul",
        "我方再部署时间倍率",
        "ally",
        "按倍率缩放我方单位再部署冷却时间（如 1.75 延长 75%）。",
        (_p("scale", "number", "再部署倍率", 1.75),),
    ),
    (
        "char_respawntime_add",
        "我方再部署时间加值",
        "ally",
        "直接增减我方单位再部署时间（秒）。",
        (_p("value", "number", "再部署增减(秒)", 15.0),),
    ),
    (
        "char_exclude",
        "禁止编入/部署干员",
        "ally",
        "按选择器（职业掩码 professionMask、部署位 buildableMask 或 charIdFilter）禁用对应我方单位。",
        (),
    ),
    (
        "global_squad_num_limit",
        "编队人数上限",
        "global",
        "限制最多可编入作战的干员数量（value）。",
        (_p("value", "number", "最大编队人数", 8.0),),
    ),
    (
        "global_squad_num_modify",
        "编队人数增减",
        "global",
        "在原编队上限基础上增减可编入干员数量（value）。",
        (_p("value", "number", "编队人数变化", -2.0),),
    ),
    (
        "global_token_cnt_add",
        "召唤物/装置初始数量增减",
        "ally",
        "增减指定召唤物或预置装置卡牌的初始持有数量。",
        (
            _p("char", "string", "单位ID(可选)", ""),
            _p("value", "number", "数量变化", 1.0),
        ),
    ),
    (
        "char_skill_cd_mul",
        "我方技能技力消耗倍率",
        "ally",
        "按倍率缩放我方干员技能的技力消耗（如 1.5 表示技力消耗 +50%）。",
        (_p("scale", "number", "技力消耗倍率", 1.5),),
    ),
    (
        "char_skill_cd_add",
        "我方技能技力消耗加值",
        "ally",
        "直接增减我方干员技能的技力消耗点数（value）。",
        (_p("value", "number", "技力消耗增减", 5.0),),
    ),
    (
        "char_skill_blackb_add",
        "我方技能黑板加值",
        "ally",
        "向指定我方技能黑板中的数值参数增减固定值。",
        (
            _p("char", "string", "干员ID(可选)", ""),
            _p("skill", "string", "技能ID(可选)", ""),
        ),
    ),
    (
        "char_skill_blackb_mul",
        "我方技能黑板倍率",
        "ally",
        "按倍率缩放指定我方技能黑板中的数值参数。",
        (
            _p("char", "string", "干员ID(可选)", ""),
            _p("skill", "string", "技能ID(可选)", ""),
        ),
    ),
    (
        "char_blockcnt_add",
        "我方阻挡数增减",
        "ally",
        "增减我方单位的阻挡数（value，如 -1）。",
        (_p("value", "number", "阻挡数变化", -1.0),),
    ),
    (
        "char_blockcnt_max",
        "我方最大阻挡数上限",
        "ally",
        "将我方单位的阻挡数限制为不超过指定最大值（value）。",
        (_p("value", "number", "阻挡上限", 1.0),),
    ),
    (
        "char_talent_blackb_assign",
        "我方天赋参数覆写",
        "ally",
        "直接覆写指定干员天赋黑板的键值。",
        (
            _p("char", "string", "干员ID", ""),
            _p("talent", "string", "天赋键(可选)", ""),
        ),
    ),
    (
        "char_group_tag_add",
        "我方附加阵营标签",
        "ally",
        "为符合条件的我方干员动态附加阵营/分组标签（tag）。",
        (_p("tag", "string", "标签名", ""),),
    ),
    (
        "char_shared_blackboard_assign",
        "我方共享黑板赋值",
        "ally",
        "向指定干员的共享黑板写入键值对。",
        (_p("char", "string", "干员ID", ""),),
    ),
    (
        "char_attack_range_assign",
        "我方普攻范围替换",
        "ally",
        "将指定干员的普攻范围替换为 RangeDB 中的 range_id。",
        (
            _p("char", "string", "干员ID", ""),
            _p("range_id", "string", "范围ID", "3-1"),
        ),
    ),
    (
        "char_skill_range_assign",
        "我方技能范围替换",
        "ally",
        "将指定干员技能范围替换为 RangeDB 中的 range_id。",
        (
            _p("char", "string", "干员ID", ""),
            _p("range_id", "string", "范围ID", "3-1"),
        ),
    ),
    (
        "char_dynamic_ability_new",
        "我方附加动态能力",
        "ally",
        "为符合条件的我方干员挂载官方动态能力（key）。",
        (_p("key", "string", "能力Prefab键", ""),),
    ),
    (
        "card_buff_by_profession",
        "按职业施加手牌增益",
        "ally",
        "为指定职业的手牌附加卡牌级效果（如部署位变更、费用修正等）。",
        (_p("buildable_type", "number", "可部署类型(可选)", 3.0),),
    ),
    (
        "card_buff_with_verify",
        "按条件施加手牌增益",
        "ally",
        "为符合选择器/char 校验条件的干员或装置手牌附加卡牌效果。",
        (
            _p("char", "string", "单位ID(可选)", ""),
            _p("buildable_type", "number", "可部署类型(1近战/2远程/3全)", 3.0),
        ),
    ),
    (
        "global_deck_placeable_char_num_add",
        "手牌侧同时部署上限增减",
        "ally",
        "通过 DeckRune 调整可同时部署在场上的单位数量上限（value）。",
        (_p("value", "number", "部署上限变化", -1.0),),
    ),
    # ---- Global / Level / Env / Map / Preprocess (37) ----
    (
        "global_initial_cost_add",
        "初始部署费用增减",
        "global",
        "增减开局初始部署费用（value）。",
        (_p("value", "number", "初始费用变化", 10.0),),
    ),
    (
        "global_deploy_cost_post_delta",
        "部署后费用增量",
        "global",
        "每次部署干员后额外扣除或增加的部署费用偏移。",
        (_p("value", "number", "费用偏移", 2.0),),
    ),
    (
        "global_cost_recovery_mul",
        "自然回费间隔倍率",
        "global",
        "缩放自然回费时间间隔（scale=2.0 表示回费速度降低 50%，0.5 表示回费翻倍）。",
        (_p("scale", "number", "回费间隔倍率", 2.0),),
    ),
    (
        "cbuff_max_cost",
        "最大部署费用设定",
        "global",
        "直接设定本关最大部署费用上限（value）。",
        (_p("value", "number", "费用上限", 99.0),),
    ),
    (
        "global_lifepoint",
        "目标生命上限设定",
        "global",
        "直接覆写本关保护目标生命值上限（value，突袭常用 1）。",
        (_p("value", "number", "目标生命值", 1.0),),
    ),
    (
        "global_lifepoint_add",
        "目标生命上限增减",
        "global",
        "在原目标生命值基础上增减（value）。",
        (_p("value", "number", "生命值变化", -2.0),),
    ),
    (
        "global_placable_char_num_add",
        "同时部署人数增减",
        "global",
        "在关卡原同时部署人数上限基础上增减（value，如 -2）。",
        (_p("value", "number", "部署人数变化", -2.0),),
    ),
    (
        "global_enemy_taunt_level_pow",
        "敌方嘲讽等级缩放",
        "global",
        "按指数/倍率调整敌方嘲讽优先级权重。",
        (_p("value", "number", "系数", 1.0),),
    ),
    (
        "global_forbid_location",
        "禁用指定部署格",
        "map",
        "使指定坐标地块无法部署干员，格式为 (row,col)|(row,col)。",
        (_p("location", "string", "禁用格列表", "(2,4)|(2,5)"),),
    ),
    (
        "global_log_info",
        "战斗日志提示信息",
        "global",
        "向 BattleLogger 输出一条调试/提示信息字符串。",
        (_p("info", "string", "提示文本", ""),),
    ),
    (
        "env_system_new",
        "挂载官方环境系统",
        "mechanic",
        "挂载官方 EnvSystem 机制预制体（key，例如 env_006_act25side_extra）。",
        (_p("key", "string", "环境系统Prefab键", "env_006_act25side_extra"),),
    ),
    (
        "env_level_script_new",
        "挂载官方关卡脚本",
        "mechanic",
        "挂载 LevelScriptDB 中声明的官方关卡脚本（level_script_id）。",
        (_p("level_script_id", "string", "关卡脚本ID", ""),),
    ),
    (
        "env_gbuff_new",
        "挂载官方全局Buff",
        "mechanic",
        "向本关注入一个官方 GlobalBuff 预制体（key）及其黑板参数。",
        (_p("key", "string", "全局Buff键", ""),),
    ),
    (
        "env_gbuff_new_with_verify",
        "挂载条件全局Buff",
        "mechanic",
        "向本关注入带单位/阵营校验过滤器的官方 GlobalBuff（key）。",
        (
            _p("key", "string", "全局Buff键", "reduce_cost_by_interval"),
            _p("interval", "number", "间隔(秒)", 5.0),
            _p("cost", "number", "费用变化", -2.0),
        ),
    ),
    (
        "env_gbuff_mul",
        "全局Buff黑板倍率",
        "mechanic",
        "按倍率缩放本关已有全局 Buff 的黑板数值参数。",
        (_p("key", "string", "目标Buff键", ""),),
    ),
    (
        "env_gbuff_add",
        "全局Buff黑板加值",
        "mechanic",
        "向本关已有全局 Buff 的黑板数值参数增减固定值。",
        (_p("key", "string", "目标Buff键", ""),),
    ),
    (
        "env_gbuff_add_with_higher_priority",
        "高优先级全局Buff加值",
        "mechanic",
        "以更高执行优先级向全局 Buff 黑板参数增减固定值。",
        (_p("key", "string", "目标Buff键", ""),),
    ),
    (
        "level_hidden_group_enable",
        "启用隐藏波次组",
        "map",
        "激活关卡波次中标记为指定 hiddenGroup 的隐藏出怪动作（key）。",
        (_p("key", "string", "隐藏波次组名", "group_1"),),
    ),
    (
        "level_hidden_group_disable",
        "关闭隐藏波次组",
        "map",
        "屏蔽关卡波次中标记为指定 hiddenGroup 的出怪动作（key）。",
        (_p("key", "string", "隐藏波次组名", "group_1"),),
    ),
    (
        "level_predefines_enable",
        "启用预置场上单位",
        "map",
        "启用 predefines 中指定 alias 的隐藏陷阱/装置/预置干员（key）。",
        (_p("key", "string", "预置单位别名", "trap_1"),),
    ),
    (
        "level_global_blackboard_assign",
        "关卡全局黑板赋值",
        "mechanic",
        "向关卡级全局数值黑板写入指定参数。",
        (_p("key", "string", "黑板键", ""), _p("value", "number", "数值", 1.0)),
    ),
    (
        "level_config_balckboard_add",
        "关卡配置黑板写入",
        "mechanic",
        "向 LevelData.options.configBlackBoard 写入配置键值（原版拼写 balckboard）。",
        (),
    ),
    (
        "level_input_card_delete",
        "移除编队指定卡牌",
        "ally",
        "从输入编队手牌中移除符合选择器或 key 条件的卡牌。",
        (_p("key", "string", "单位ID(可选)", ""),),
    ),
    (
        "level_predefine_tokens_random_spawn_on_tile",
        "预置装置随机生成于地块",
        "map",
        "将预置装置实例按规则随机生成到指定地块集合上。",
        (_p("key", "string", "装置别名", ""),),
    ),
    (
        "level_predefines_cards_enable",
        "启用预置手牌装置",
        "map",
        "启用 predefines.tokenCards 中原本隐藏的装置卡牌（key）。",
        (_p("key", "string", "预置卡牌别名", ""),),
    ),
    (
        "level_shuffle_deck_cost",
        "随机打乱手牌费用",
        "global",
        "在战斗开始时将编队内干员的部署费用随机洗牌互换。",
        (),
    ),
    (
        "level_deck_cards_enable",
        "启用指定手牌卡组",
        "ally",
        "启用编队/预置卡组中的指定卡牌条目。",
        (_p("key", "string", "卡牌别名", ""),),
    ),
    (
        "level_enemy_replace",
        "敌人替换",
        "enemy",
        "将本关出怪队列中的来源敌人 key 替换为目标敌人 value（目标须存在于 enemyDbRefs）。",
        (
            _p("key", "string", "原敌人ID", "enemy_1007_slime"),
            _p("value", "string", "替换为敌人ID", "enemy_1007_slime_2"),
        ),
    ),
    (
        "level_predefines_skill_replace",
        "替换预置单位技能",
        "map",
        "替换预置干员或装置的技能配置（key / skill）。",
        (
            _p("key", "string", "预置单位别名", ""),
            _p("skill", "string", "新技能ID", ""),
        ),
    ),
    (
        "insert_token_card",
        "插入额外装置/召唤物手牌",
        "mechanic",
        "向玩家手牌插入额外装置或召唤物（token_key、cnt、skill、skill_level）。",
        (
            _p("token_key", "string", "装置/召唤物ID", "trap_001_crate"),
            _p("cnt", "number", "数量", 1.0),
        ),
    ),
    (
        "assign_global_blackboard",
        "全局字符串黑板赋值",
        "mechanic",
        "向战斗全局黑板写入字符串或数值键值对。",
        (),
    ),
    (
        "map_tile_blackb_mul",
        "地块黑板参数倍率",
        "map",
        "按倍率缩放指定地块（tile）的黑板数值参数（如医疗符文回复量、源石地板伤害等）。",
        (_p("tile", "string", "地块键", "tile_healing"),),
    ),
    (
        "map_tile_blackb_add",
        "地块黑板参数加值",
        "map",
        "向指定地块（tile）的黑板数值参数增减固定值。",
        (_p("tile", "string", "地块键", "tile_healing"),),
    ),
    (
        "map_tile_blackb_assign",
        "地块黑板参数覆写",
        "map",
        "直接覆写指定地块（tile）的黑板键值。",
        (_p("tile", "string", "地块键", "tile_healing"),),
    ),
    (
        "assign_other_rune_blackb",
        "覆写其他词条黑板",
        "mechanic",
        "预处理阶段按 rune_alias 覆写其他词条的黑板参数。",
        (_p("rune_alias", "string", "目标词条别名", ""),),
    ),
    (
        "add_other_rune_blackb",
        "累加其他词条黑板",
        "mechanic",
        "预处理阶段按 rune_alias 向其他词条的数值黑板累加偏移。",
        (_p("rune_alias", "string", "目标词条别名", ""),),
    ),
    (
        "exclude_other_rune",
        "排除其他词条",
        "mechanic",
        "预处理阶段按 rune_alias（可用 | 分隔）屏蔽指定其他词条。",
        (_p("key", "string", "排除词条别名", ""),),
    ),
)

RUNE_KEY_METADATA: list[dict[str, Any]] = [
    {
        "key": key,
        "label": label,
        "category": cat,
        "description": desc,
        "affects_map": key in MAP_AFFECTING_RUNE_KEYS,
        "params": list(params),
    }
    for key, label, cat, desc, params in _RUNE_KEY_SPECS
]

RUNE_KEY_BY_NAME: dict[str, dict[str, Any]] = {entry["key"]: entry for entry in RUNE_KEY_METADATA}

if frozenset(RUNE_KEY_BY_NAME.keys()) != OFFICIAL_RUNE_KEYS:
    missing = sorted(OFFICIAL_RUNE_KEYS - set(RUNE_KEY_BY_NAME.keys()))
    extra = sorted(set(RUNE_KEY_BY_NAME.keys()) - OFFICIAL_RUNE_KEYS)
    raise RuntimeError(f"RUNE_KEY_METADATA drift from OFFICIAL_RUNE_KEYS: missing={missing}, extra={extra}")


def infer_rune_category(key: str) -> str:
    """Infer editor affix category from a canonical RuneManager key."""
    canon = canonicalize_rune_key(key)
    meta = RUNE_KEY_BY_NAME.get(canon)
    if meta is not None:
        return str(meta["category"])
    if canon.startswith("enemy_"):
        return "enemy"
    if canon.startswith(("char_", "card_")):
        return "ally"
    if canon in MAP_AFFECTING_RUNE_KEYS or canon.startswith("map_"):
        return "map"
    if canon.startswith(("env_", "assign_", "add_other", "exclude_other", "insert_token")):
        return "mechanic"
    if canon.startswith("global_"):
        return "global"
    return "custom"


def infer_affix_category(runes: Sequence[Mapping[str, Any]]) -> str:
    """Choose the primary category of an affix from its constituent runes."""
    if not runes:
        return "custom"
    cats = [infer_rune_category(str(r.get("key") or "")) for r in runes if isinstance(r, Mapping)]
    for pref in ("map", "mechanic", "enemy", "ally", "global"):
        if pref in cats:
            return pref
    return cats[0] if cats else "custom"


def _build_guided_templates() -> list[dict[str, Any]]:
    """Curated guided affix templates covering the top gameplay patterns."""

    def _tpl(
        tid: str,
        name: str,
        description: str,
        category: str,
        runes: list[dict[str, Any]],
        *,
        scope: str = "always",
        score: float = 0.0,
    ) -> dict[str, Any]:
        return {
            "id": tid,
            "name": name,
            "description": description,
            "enabled": True,
            "category": category,
            "scope": scope,
            "score": float(score),
            "mutex_group": None,
            "essential": False,
            "source": "template",
            "source_ref": tid,
            "runes": runes,
        }

    return [
        # ---- Enemy ----
        _tpl(
            "tpl_enemy_global_stats",
            "敌方全局生命/攻击/防御强化",
            "所有敌人生命值 +50%、攻击力 +30%、防御力 +20%。",
            "enemy",
            [{"key": "enemy_attribute_mul", "blackboard": {"max_hp": 1.5, "atk": 1.3, "def": 1.2}}],
        ),
        _tpl(
            "tpl_enemy_elite_boost",
            "精英与领袖敌人强化",
            "所有精英与领袖敌人生命值 +80%、攻击力 +40%。",
            "enemy",
            [
                {
                    "key": "enemy_attribute_mul",
                    "selector": {"enemyLevelTypeFilter": ["ELITE", "BOSS"]},
                    "blackboard": {"max_hp": 1.8, "atk": 1.4},
                }
            ],
        ),
        _tpl(
            "tpl_enemy_specific_boost",
            "指定敌人强化",
            "指定单个敌人（修改 enemy ID）的生命值与攻击力大幅提升。",
            "enemy",
            [
                {
                    "key": "enemy_attribute_mul",
                    "blackboard": {"enemy": "enemy_1007_slime", "max_hp": 2.0, "atk": 1.5},
                }
            ],
        ),
        _tpl(
            "tpl_enemy_speed_res_weight",
            "敌方攻速/移速/法抗/重量强化",
            "所有敌人攻击速度 +30、移速 +0.3、法术抗性 +20、重量等级 +2。",
            "enemy",
            [
                {
                    "key": "enemy_attribute_add",
                    "blackboard": {"attack_speed": 30.0, "move_speed": 0.3, "magic_resistance": 20.0},
                },
                {"key": "enemy_weight_add", "blackboard": {"value": 2.0}},
            ],
        ),
        _tpl(
            "tpl_enemy_immune_control",
            "敌方获得免控抗性",
            "所有敌人免疫晕眩、冻结与沉睡控制效果。",
            "enemy",
            [{"key": "enemy_abnormal_immune", "blackboard": {"stun": 1.0, "frozen": 1.0, "sleeping": 1.0}}],
        ),
        _tpl(
            "tpl_enemy_replace",
            "敌人替换",
            "将本关指定来源敌人替换为目标精英/高阶敌人（目标须在本关敌人列表中）。",
            "enemy",
            [{"key": "level_enemy_replace", "blackboard": {"key": "enemy_1007_slime", "value": "enemy_1007_slime_2"}}],
        ),
        # ---- Ally ----
        _tpl(
            "tpl_ally_stats_debuff",
            "我方攻击与生命削弱",
            "所有我方单位攻击力 -25%、生命值 -25%。",
            "ally",
            [
                {
                    "key": "char_attribute_mul",
                    "selector": {"professionMask": 1023, "buildableMask": 3},
                    "blackboard": {"atk": 0.75, "max_hp": 0.75},
                }
            ],
        ),
        _tpl(
            "tpl_ally_cost_double",
            "职业部署费用翻倍",
            "先锋与狙击干员部署费用提升至 2 倍（可在选择器调整职业掩码）。",
            "ally",
            [
                {
                    "key": "char_cost_mul",
                    "selector": {"professionMask": 514, "buildableMask": 3},
                    "blackboard": {"scale": 2.0},
                }
            ],
        ),
        _tpl(
            "tpl_ally_ban_profession",
            "禁止特定职业/高台/地面",
            "禁止编入与部署指定职业干员（默认近卫，可调整 professionMask 或 buildableMask）。",
            "ally",
            [
                {
                    "key": "char_exclude",
                    "selector": {"professionMask": 1, "buildableMask": 3},
                    "blackboard": {},
                }
            ],
        ),
        _tpl(
            "tpl_ally_respawn_extend",
            "再部署时间延长",
            "所有我方干员再部署时间延长 75%。",
            "ally",
            [
                {
                    "key": "char_respawntime_mul",
                    "selector": {"professionMask": 1023, "buildableMask": 3},
                    "blackboard": {"scale": 1.75},
                }
            ],
        ),
        _tpl(
            "tpl_ally_skill_cd_slow",
            "技力消耗增加",
            "所有我方干员技能技力消耗 +50%。",
            "ally",
            [
                {
                    "key": "char_skill_cd_mul",
                    "selector": {"professionMask": 1023, "buildableMask": 3},
                    "blackboard": {"scale": 1.5},
                }
            ],
        ),
        _tpl(
            "tpl_ally_block_minus",
            "近战阻挡数 -1",
            "所有近战位干员阻挡数 -1。",
            "ally",
            [
                {
                    "key": "char_blockcnt_add",
                    "selector": {"professionMask": 1023, "buildableMask": 1},
                    "blackboard": {"value": -1.0},
                }
            ],
        ),
        # ---- Global ----
        _tpl(
            "tpl_global_challenge_base",
            "突袭基础（目标生命=1 + 敌方攻血×1.2）",
            "突袭模式下保护目标生命上限设为 1，且所有敌人攻击力与生命值提升至 120%。",
            "global",
            [
                {"key": "global_lifepoint", "blackboard": {"value": 1.0}},
                {"key": "enemy_attribute_mul", "blackboard": {"max_hp": 1.2, "atk": 1.2}},
            ],
            scope="challenge",
        ),
        _tpl(
            "tpl_global_lifepoint_1",
            "目标生命上限 = 1",
            "我方保护目标可承受的敌方数量变为 1。",
            "global",
            [{"key": "global_lifepoint", "blackboard": {"value": 1.0}}],
        ),
        _tpl(
            "tpl_global_cost_recovery_slow",
            "自然回费减速 50%",
            "部署费用的自然回复速度降低 50%（回费间隔 ×2.0）。",
            "global",
            [{"key": "global_cost_recovery_mul", "blackboard": {"scale": 2.0}}],
        ),
        _tpl(
            "tpl_global_deploy_squad_limit",
            "部署上限与编队上限削减",
            "可同时部署单位数量 -2，且最多编入 8 名干员进入作战。",
            "global",
            [
                {"key": "global_placable_char_num_add", "blackboard": {"value": -2.0}},
                {"key": "global_squad_num_limit", "blackboard": {"value": 8.0}},
            ],
        ),
        # ---- Map / Wave ----
        _tpl(
            "tpl_map_forbid_tiles",
            "禁用指定部署格",
            "禁用地图上指定 (行,列) 坐标的干员部署位。",
            "map",
            [{"key": "global_forbid_location", "blackboard": {"location": "(2,4)|(2,5)"}}],
        ),
        _tpl(
            "tpl_map_hidden_group",
            "启用/关闭隐藏波次组",
            "激活关卡中标记为指定 hiddenGroup 的隐藏波次动作。",
            "map",
            [{"key": "level_hidden_group_enable", "blackboard": {"key": "group_1"}}],
        ),
        _tpl(
            "tpl_map_predefines_enable",
            "启用隐藏陷阱/预置装置",
            "激活 predefines 中默认隐藏的指定别名陷阱或装置。",
            "map",
            [{"key": "level_predefines_enable", "blackboard": {"key": "trap_1"}}],
        ),
        # ---- Mechanic ----
        _tpl(
            "tpl_mech_global_buff",
            "挂载官方全局 Buff",
            "向战场注入官方条件全局 Buff（可自定义 key 与黑板参数）。",
            "mechanic",
            [
                {
                    "key": "env_gbuff_new_with_verify",
                    "blackboard": {"key": "reduce_cost_by_interval", "interval": 5.0, "cost": -2.0},
                }
            ],
        ),
        _tpl(
            "tpl_mech_env_system",
            "挂载官方环境系统",
            "向战场挂载官方 EnvSystem 机制（例如孤星重力 env_006_act25side_extra）。",
            "mechanic",
            [{"key": "env_system_new", "blackboard": {"key": "env_006_act25side_extra"}}],
        ),
    ]


def _get_extra_table_schema() -> TableSchema | None:
    global _EXTRA_SCHEMA_CACHE
    with _CATALOG_LOCK:
        if _EXTRA_SCHEMA_CACHE is not None:
            return _EXTRA_SCHEMA_CACHE
        try:
            mat_key = material_directory(state=STATE)
            src = client_source(mat_key, state=STATE)
        except Exception:
            return None
        if src is None:
            return None
        decls = extract_table_declarations(
            src / BINARY_PATH,
            src / METADATA_PATH,
            roots=(
                "Torappu.CrisisV2SharedData",
                "Torappu.StageTable",
            ),
        )
        _EXTRA_SCHEMA_CACHE = TableSchema("affix-catalog-schema", decls)
        return _EXTRA_SCHEMA_CACHE


def _convert_official_runes(
    raw_runes: Sequence[Mapping[str, Any]] | None,
    *,
    legacy: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Convert raw FlatBuffers ``RuneData[]`` or ``LegacyInLevelRuneData[]`` into editor runes + merged blackboard."""
    converted: list[dict[str, Any]] = []
    merged_bb_for_desc: dict[str, Any] = {}
    for raw_r in raw_runes or ():
        if not isinstance(raw_r, Mapping):
            continue
        raw_key = str(raw_r.get("key") or "").strip().lower()
        # Normalize Hypergryph's single recalRune_01-03 token_build_b typo (`deck_card_buff` -> `card_buff_with_verify`)
        # and canonicalize all registered legacy `cbuff_/ebuff_/gbuff_` aliases into OFFICIAL_RUNE_KEYS.
        if raw_key == "deck_card_buff":
            canon_key = "card_buff_with_verify"
        else:
            canon_key = canonicalize_rune_key(raw_key)
        if canon_key not in OFFICIAL_RUNE_KEYS:
            continue

        bb_dict = blackboard_list_to_dict(raw_r.get("blackboard"))
        for bk, bv in bb_dict.items():
            merged_bb_for_desc.setdefault(bk.lower(), bv)

        if legacy:
            sel_in: dict[str, Any] = {}
            pm = raw_r.get("professionMask")
            bm = raw_r.get("buildableMask")
            if isinstance(pm, int) and pm != 0:
                sel_in["professionMask"] = pm
            if isinstance(bm, int) and bm != 0:
                sel_in["buildableMask"] = bm
            sel = compact_selector(sel_in)
        else:
            sel = compact_selector(raw_r.get("selector"))

        rune_out: dict[str, Any] = {"key": canon_key, "blackboard": bb_dict}
        if sel:
            rune_out["selector"] = sel
        converted.append(rune_out)
    return converted, merged_bb_for_desc


def _short_title(desc: str, fallback: str) -> str:
    first_line = next((ln.strip() for ln in desc.splitlines() if ln.strip()), "")
    if not first_line:
        return fallback
    if len(first_line) <= 34:
        return first_line
    for sep in ("，", "；", "。", ","):
        if sep in first_line:
            clause = first_line.split(sep, 1)[0].strip()
            if 4 <= len(clause) <= 34:
                return clause
    return first_line[:32] + "…"


def _load_crisis_stages_uncached() -> tuple[list[dict[str, Any]], bool]:
    """Decode all 8 stage-bound RecalRune Crisis stages (when client initialized) + 48 historical stages."""
    schema = _get_extra_table_schema()
    stages_out: list[dict[str, Any]] = []
    has_live_client = False

    if schema is not None:
        with open_client_objects(STATE) as (_reader, index, objects):
            cur = index.connection.cursor()
            row = cur.execute(
                "SELECT logical_name FROM assets WHERE logical_name LIKE 'gamedata/excel/crisis_v2_table%' LIMIT 1"
            ).fetchone()
            if row:
                has_live_client = True
                raw = objects.text(index.asset(row[0]))
                tr = TableReader(
                    memoryview(raw)[128:],
                    schema,
                    projection={"Torappu.CrisisV2SharedData": {"recalRuneData"}},
                )
                cv2 = tr.object(tr.indirect(0), "Torappu.CrisisV2SharedData", "crisis_v2_table")
            else:
                cv2 = {}
    else:
        cv2 = {}

    seasons = (cv2.get("recalRuneData") or {}).get("seasons") or {}
    sorted_seasons = sorted(
        seasons.items(),
        key=lambda kv: (int((kv[1] or {}).get("sortId") or 0), str(kv[0])),
    )
    for season_id, season_doc in sorted_seasons:
        if not isinstance(season_doc, Mapping):
            continue
        for st_key, st_doc in sorted((season_doc.get("stages") or {}).items()):
            if not isinstance(st_doc, Mapping):
                continue
            stage_id = str(st_doc.get("stageId") or st_key).strip()
            level_id = str(st_doc.get("levelId") or "").strip()
            st_name = str(st_doc.get("levelName") or st_doc.get("levelCode") or stage_id).strip()
            source_name = str(st_doc.get("sourceName") or "").strip()
            level_code = str(st_doc.get("levelCode") or "").strip()
            raw_junior = st_doc.get("juniorMedalScore")
            if raw_junior is None:
                raw_junior = st_doc.get("juniorScore")
            raw_senior = st_doc.get("seniorMedalScore")
            if raw_senior is None:
                raw_senior = st_doc.get("seniorScore")
            junior_score = int(raw_junior or 0)
            senior_score = int(raw_senior or 0)

            contracts: list[dict[str, Any]] = []
            rune_items = list((st_doc.get("runes") or {}).items())
            rune_items.sort(key=lambda kv: (int((kv[1] or {}).get("sortId") or 0), str(kv[0])))
            for rk, rv in rune_items:
                if not isinstance(rv, Mapping):
                    continue
                rune_id = str(rv.get("runeId") or rk).strip()
                packed = rv.get("packedRune") if isinstance(rv.get("packedRune"), Mapping) else {}
                runes, desc_bb = _convert_official_runes(packed.get("runes"))
                raw_desc = str(packed.get("description") or "")
                desc = clean_affix_text(raw_desc, desc_bb)
                score = float(rv.get("score") if rv.get("score") is not None else (packed.get("points") or 0.0))
                raw_mutex = rv.get("exclusiveGroupId")
                mutex_group = str(raw_mutex).strip() if isinstance(raw_mutex, str) and raw_mutex.strip() else None
                essential = bool(rv.get("essential", False))
                is_fixed_base = essential and mutex_group is None

                contracts.append(
                    {
                        "id": rune_id,
                        "name": _short_title(desc, rune_id),
                        "description": desc,
                        "enabled": is_fixed_base,
                        "category": infer_affix_category(runes),
                        "scope": "always" if is_fixed_base else "optional",
                        "score": clean_float(score),
                        "mutex_group": mutex_group,
                        "essential": essential,
                        "source": "official_crisis",
                        "source_ref": f"{season_id}:{stage_id}:{rune_id}",
                        "runes": runes,
                    }
                )

            stages_out.append(
                {
                    "stage_id": stage_id,
                    "level_id": level_id,
                    "season_id": str(season_id),
                    "era": "recalrune",
                    "name": st_name,
                    "source_name": source_name,
                    "level_code": level_code,
                    "junior_score": junior_score,
                    "senior_score": senior_score,
                    "contracts": contracts,
                }
            )

    seen_stage_ids = {str(st["stage_id"]).lower() for st in stages_out}
    for hist_st in load_historical_crisis_stages():
        hsid = str(hist_st.get("stage_id") or "").strip()
        if not hsid or hsid.lower() in seen_stage_ids:
            continue
        seen_stage_ids.add(hsid.lower())
        stages_out.append(hist_st)

    return stages_out, has_live_client


def get_crisis_stages() -> list[dict[str, Any]]:
    """Return all 56 stage-bound official Crisis stages (8 RecalRune + 30 CC v1 + 18 CC v2)."""
    global _CRISIS_STAGES_CACHE
    with _CATALOG_LOCK:
        if _CRISIS_STAGES_CACHE is None:
            stages, has_live = _load_crisis_stages_uncached()
            if has_live:
                _CRISIS_STAGES_CACHE = stages
            return copy.deepcopy(stages)
        return copy.deepcopy(_CRISIS_STAGES_CACHE)


def find_crisis_stage(stage_id: str) -> dict[str, Any] | None:
    """Resolve any official Crisis stage by ``stage_id``, short alias, ``level_id``, ``level_code``, or ``name``."""
    q = str(stage_id or "").strip()
    if not q:
        return None
    q_low = q.lower()
    q_short = q_low.removeprefix("level_")
    for st in get_crisis_stages():
        sid_low = str(st.get("stage_id") or "").lower()
        lid_low = str(st.get("level_id") or "").lower()
        code_low = str(st.get("level_code") or "").lower()
        if (
            q_low in (sid_low, lid_low)
            or (code_low and q_low == code_low)
            or q_short == sid_low.removeprefix("level_")
            or q == st.get("name")
        ):
            return st
    return None


def compile_crisis_contracts(
    stage_id: str,
    selected_affix_ids: Sequence[str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], float]:
    """Validate & compile a RecalRune Crisis stage's fixed base + selected contracts into strict 5-key ``PackedRuneData``."""
    stage = find_crisis_stage(stage_id)
    if stage is None:
        raise ValueError(f"未找到危机合约关卡: {stage_id!r}")

    contracts = stage.get("contracts") or []
    contracts_by_id = {str(c["id"]): c for c in contracts}
    selected_set = {str(x).strip() for x in (selected_affix_ids or ()) if str(x).strip()}

    unknown_ids = sorted(selected_set - set(contracts_by_id.keys()))
    if unknown_ids:
        raise ValueError(f"危机合约关卡 {stage['stage_id']} 中不存在合约: {', '.join(unknown_ids)}")

    active_contracts: list[dict[str, Any]] = []
    selected_by_mutex: dict[str, list[str]] = {}
    essential_groups: set[str] = set()

    for contract in contracts:
        cid = str(contract["id"])
        mg = contract.get("mutex_group")
        is_essential = bool(contract.get("essential", False))
        is_fixed_base = contract.get("scope") == "always" or (is_essential and not mg)

        if is_essential and mg:
            essential_groups.add(str(mg))

        if is_fixed_base:
            active_contracts.append(contract)
        elif cid in selected_set:
            active_contracts.append(contract)
            if mg:
                selected_by_mutex.setdefault(str(mg), []).append(cid)

    for mg, picked_ids in selected_by_mutex.items():
        if len(picked_ids) > 1:
            raise ValueError(f"互斥合约组 {mg!r} 不能同时选择多个合约: {', '.join(picked_ids)}")

    for mg in sorted(essential_groups):
        if not selected_by_mutex.get(mg):
            raise ValueError(f"必选互斥合约组 {mg!r} 尚未选择任何合约")

    raw_packages = [
        {
            "id": str(c["id"]),
            "points": float(c.get("score") or 0.0),
            "mutexGroupKey": c.get("mutex_group"),
            "description": c.get("description") or c.get("name") or None,
            "runes": c.get("runes") or [],
        }
        for c in active_contracts
    ]
    rune_packages = normalize_rune_packages(raw_packages, validate_keys=True)
    total_score = clean_float(sum(float(c.get("score") or 0.0) for c in active_contracts))
    return stage, active_contracts, rune_packages, total_score


def _extract_challenge_condition_text(raw_desc: str | None) -> str | None:
    cleaned = clean_affix_text(raw_desc)
    if not cleaned:
        return None
    # Official `#f#` and `#s` descriptions embed "<@lv.fs>附加条件：</>\\n..."
    m = _CHALLENGE_PREFIX_RE.search(cleaned)
    if m:
        body = m.group(1).strip()
        if body:
            return body
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    return "\n".join(lines) if lines else None


def lookup_stage_challenge_description(stage_id: str, level_id: str | None = None) -> str | None:
    """Look up the official Challenge/SixStar Mode (``#f#`` / ``#s``) condition text from ``stage_table``."""
    global _CHALLENGE_DESC_CACHE
    with _CATALOG_LOCK:
        if _CHALLENGE_DESC_CACHE is None:
            table_map: dict[str, str] = {}
            schema = _get_extra_table_schema()
            if schema is None:
                return None
            with open_client_objects(STATE) as (_reader, index, objects):
                cur = index.connection.cursor()
                row = cur.execute(
                    "SELECT logical_name FROM assets WHERE logical_name LIKE 'gamedata/excel/stage_table%' LIMIT 1"
                ).fetchone()
                if row:
                    raw = objects.text(index.asset(row[0]))
                    tr = TableReader(
                        memoryview(raw)[128:],
                        schema,
                        projection={
                            "Torappu.StageTable": {"stages"},
                            "Torappu.StageData": {
                                "stageId",
                                "levelId",
                                "code",
                                "hardStagedId",
                                "sixStarStageId",
                                "description",
                            },
                        },
                    )
                    st_doc = tr.object(tr.indirect(0), "Torappu.StageTable", "stage_table")
                    stages = st_doc.get("stages") or {}
                    for sid, srow in stages.items():
                        if not isinstance(srow, Mapping):
                            continue
                        hsid = srow.get("hardStagedId") or srow.get("sixStarStageId")
                        if not hsid:
                            continue
                        hrow = stages.get(hsid)
                        if not isinstance(hrow, Mapping):
                            continue
                        cond = _extract_challenge_condition_text(hrow.get("description"))
                        if not cond:
                            continue
                        table_map[str(sid)] = cond
                        table_map[str(hsid)] = cond
                        code = str(srow.get("code") or "").strip().lower()
                        if code:
                            table_map.setdefault(f"code:{code}", cond)
                        lid = str(srow.get("levelId") or "").strip().lower()
                        if lid:
                            table_map.setdefault(f"level:{lid}", cond)
            _CHALLENGE_DESC_CACHE = table_map
        cache = _CHALLENGE_DESC_CACHE

    sid_s = str(stage_id or "").strip()
    if sid_s in cache:
        return cache[sid_s]
    if f"code:{sid_s.lower()}" in cache:
        return cache[f"code:{sid_s.lower()}"]
    if level_id:
        lid_key = f"level:{str(level_id).strip().lower()}"
        if lid_key in cache:
            return cache[lid_key]
    return None


def load_affixes_catalog() -> dict[str, Any]:
    """Return the clean Layer 4 authoring catalog (21 universal templates, 83 official rune keys, stats)."""
    global _CATALOG_CACHE
    with _CATALOG_LOCK:
        if _CATALOG_CACHE is None:
            templates = _build_guided_templates()
            crisis_stages = get_crisis_stages()
            _CATALOG_CACHE = {
                "templates": templates,
                "rune_keys": copy.deepcopy(RUNE_KEY_METADATA),
                "stats": {
                    "template_count": len(templates),
                    "rune_key_count": len(RUNE_KEY_METADATA),
                    "crisis_stage_count": len(crisis_stages),
                },
            }
        return copy.deepcopy(_CATALOG_CACHE)


__all__ = [
    "RUNE_KEY_BY_NAME",
    "RUNE_KEY_METADATA",
    "blackboard_list_to_dict",
    "clean_affix_text",
    "clean_float",
    "compact_selector",
    "compile_crisis_contracts",
    "find_crisis_stage",
    "get_crisis_stages",
    "infer_affix_category",
    "infer_rune_category",
    "load_affixes_catalog",
    "lookup_stage_challenge_description",
]
