#!/usr/bin/env python3
"""Boss Blueprint Compiler for Arknights.

Compiles iconic Arknights Bosses from Unity AssetBundle prefabs (`enm_pfb_*.ab`),
`enemy_database.json`, `enemy_handbook_table.json`, and `buff_template_data` BSON
into the exact same Blueprint IR (`public/data/operators/enemy_*.json`) used by
operators, and merges them into `public/data/index.json` with `entityType: "boss"`.

Usage:
    PYTHONPATH=<path-to-Ark-Unpacker> \
    ark-battle/.venv/bin/python \
        apps/operator-blueprint/compiler/compile_bosses.py \
        [--bosses enemy_1506_patrt ...]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import UnityPy

# Ensure sibling compiler modules are importable
COMPILER_DIR = Path(__file__).resolve().parent
if str(COMPILER_DIR) not in sys.path:
    sys.path.insert(0, str(COMPILER_DIR))

import compile_blueprints as cb  # noqa: E402
from compile_blueprints import (  # noqa: E402
    AB_WIN,
    ABILITY_EVENT_LABELS,
    OUT_DATA_DIR,
    REPO_ROOT,
    ComponentInfo,
    DataContext,
    GameObjectNode,
    GraphBuilder,
    OperatorCompiler,
    ParsedBundle,
    bb_placeholder,
    extract_buff_blackboard,
    is_presentation_component,
    label_for_class,
    parse_serialized_actions,
    strip_rich_tags,
)


# =============================================================================
# Paths & Constants
# =============================================================================

def _resolve_enemy_db() -> Path:
    if os.environ.get("ARKSTUDIO_CLIENT_DATA_DIR", "").strip():
        cand = Path(os.environ["ARKSTUDIO_CLIENT_DATA_DIR"]).expanduser().resolve() / "enemy_database.json"
        if cand.is_file():
            return cand
    for cand in (
        REPO_ROOT / "analysis/hotupdate/current/client_data/enemy_database.json",
        REPO_ROOT / "analysis/current/client_data/enemy_database.json",
        REPO_ROOT / "analysis/client_data/enemy_database.json",
    ):
        if cand.is_file():
            return cand
    return REPO_ROOT / "analysis/current/client_data/enemy_database.json"


def _resolve_enemy_handbook() -> Path:
    if os.environ.get("ARKSTUDIO_GAMEDATA_DIR", "").strip():
        cand = Path(os.environ["ARKSTUDIO_GAMEDATA_DIR"]).expanduser().resolve() / "enemy_handbook_table.json"
        if cand.is_file():
            return cand
    if os.environ.get("ARKSTUDIO_CLIENT_DATA_DIR", "").strip():
        cand = Path(os.environ["ARKSTUDIO_CLIENT_DATA_DIR"]).expanduser().resolve() / "enemy_handbook_table.json"
        if cand.is_file():
            return cand
    for cand in (
        REPO_ROOT / "analysis/hotupdate/current/client_data/enemy_handbook_table.json",
        REPO_ROOT / "analysis/client_data/enemy_handbook_table.json",
    ):
        if cand.is_file():
            return cand
    return REPO_ROOT / "analysis/client_data/enemy_handbook_table.json"


ENEMY_DB_PATH = _resolve_enemy_db()
ENEMY_HANDBOOK_PATH = _resolve_enemy_handbook()
ENEMY_PREFABS_DIR = AB_WIN / "battle"

TARGET_BOSSES: list[str] = [
    "enemy_1506_patrt",
    "enemy_1510_frstar2",
    "enemy_1520_empgrd",
    "enemy_1515_bsnake",
    "enemy_1542_wdslm",
    "enemy_2089_skzjkl",
    "enemy_2157_shadvr",
]

IMMUNITY_FIELDS: list[tuple[str, str]] = [
    ("StunImmune", "晕眩"),
    ("SilenceImmune", "沉默"),
    ("SleepImmune", "沉睡"),
    ("FrozenImmune", "冻结"),
    ("LevitateImmune", "浮空"),
    ("DisarmedCombatImmune", "战栗"),
    ("FearedImmune", "恐惧"),
    ("PalsyImmune", "麻痹"),
    ("AttractImmune", "诱导"),
    ("TeleportImmune", "传送"),
    ("GroundBoundImmune", "束地"),
    ("IsolateImmune", "孤立"),
]

# Register Boss-specific Unity component classes in compile_blueprints runtime maps
# (in-memory only; compile_blueprints.py on disk remains untouched).
BOSS_CLASS_LABELS: dict[str, str] = {
    "Enemy": "Boss 实体",
    "MoveController": "移动控制器",
    "EnemySkill": "Boss 技能",
    "RebornTalent": "重生/转阶段天赋",
    "ActionToOwner": "对宿主执行动作",
    "BuffDuringCasting": "施放期间挂 Buff",
    "PassiveAttachmentAbility": "攻击/受击附着能力",
    "SpawnTokenOnTileAbility": "地块召唤能力",
    "ProjectileToTileOnceAbility": "地块弹道能力",
    "ProjectileToTileWithExtraActionsAbility": "地块弹道（含附加动作）",
    "BsnakeScreenAttack": "全屏火雨攻击",
    "WdslmsStandAbility": "变形者分身集群登记",
    "BsnakeSummonHint": "召唤预告表现",
    "ScreenEffectEmitter": "全屏特效发射器",
    "EmptyActiveAbility": "空主动能力",
    "AlwaysTrigger": "常驻自动触发器",
    "NeverTrigger": "外部/事件触发器 (NeverTrigger)",
    "LevelBranchTrigger": "关卡分支触发器",
    "TileTrigger": "地块触发器",
    "GroupTrigger": "组合条件触发器",
    "PhysicsRange": "物理判定范围",
    "ConstBoxRange": "固定网格范围",
    "AdvancedSelectorWithBuildableType": "按部署位类型选择器",
    "AdvancedSelectorWithTagAndBuffKey": "按标签与 Buff 选择器",
    "AdvancedCharacterValidator": "干员目标校验器",
    "EmpgrdTalentSelector": "国度目标选择器",
}
cb.CLASS_LABELS.update(BOSS_CLASS_LABELS)

cb.ABILITY_BEHAVIOUR_CLASSES.update({"ActionToOwner", "BuffDuringCasting"})
cb.SELECTOR_CLASSES.update(
    {
        "AlwaysTrigger",
        "NeverTrigger",
        "LevelBranchTrigger",
        "TileTrigger",
        "GroupTrigger",
        "PhysicsRange",
        "ConstBoxRange",
        "AdvancedSelectorWithBuildableType",
        "AdvancedSelectorWithTagAndBuffKey",
        "AdvancedCharacterValidator",
        "EmpgrdTalentSelector",
    }
)
cb.PRESENTATION_CLASSES.update({"BsnakeSummonHint", "ScreenEffectEmitter", "MoveController"})
cb.SKILL_CLASSES.add("EnemySkill")

BOSS_IGNORED_GO_NAMES = {"Graphic", "Effects", "Animator", "Spine", "Mesh", "Shadow", "Others"}


# =============================================================================
# Enemy Database Normalization Helpers
# =============================================================================

def _parse_bb_field(raw_bb: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(raw_bb, dict):
        for k, v in raw_bb.items():
            out[str(k)] = v
    elif isinstance(raw_bb, list):
        for item in raw_bb:
            if not isinstance(item, dict):
                continue
            k = item.get("Key", item.get("key"))
            if not k:
                continue
            vstr = item.get("ValueStr", item.get("valueStr"))
            val = item.get("Value", item.get("value", 0))
            out[str(k)] = vstr if vstr not in (None, "") else val
    return out


def _defined_val(field: Any, default: Any) -> Any:
    if isinstance(field, dict):
        if field.get("MDefined"):
            return field.get("MValue", default)
        return default
    if field is not None:
        return field
    return default


def _num(val: Any, default: float = 0.0) -> int | float:
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if val.is_integer() and abs(val) >= 10 else round(val, 4)
    try:
        f = float(val)
        return int(f) if f.is_integer() and abs(f) >= 10 else round(f, 4)
    except Exception:
        return default


def build_merged_boss_levels(raw_levels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge level 0 defaults into every level k (respecting MDefined flags)."""
    sorted_levels = sorted(raw_levels, key=lambda x: int(x.get("Level", 0)))
    if not sorted_levels:
        return []

    lv0_ed = sorted_levels[0].get("EnemyData") or {}
    lv0_attrs_raw = lv0_ed.get("Attributes") or {}

    base_attrs_map: dict[str, Any] = {}
    for k, v in lv0_attrs_raw.items():
        if isinstance(v, dict):
            base_attrs_map[k] = v.get("MValue")
        else:
            base_attrs_map[k] = v

    base_range_radius = _defined_val(lv0_ed.get("RangeRadius"), -1.0)
    base_life_reduce = _defined_val(lv0_ed.get("LifePointReduce"), 1)
    base_talent_bb = _parse_bb_field(lv0_ed.get("TalentBlackboard"))

    base_skills_order: list[str] = []
    base_skills_by_low: dict[str, dict[str, Any]] = {}
    for sk in lv0_ed.get("Skills") or []:
        pk = sk.get("PrefabKey")
        if not pk:
            continue
        low = pk.lower()
        if low not in base_skills_by_low:
            base_skills_order.append(low)
        base_skills_by_low[low] = {
            "prefabKey": pk,
            "cooldown": float(sk.get("Cooldown", 0.0) or 0.0),
            "initCooldown": float(sk.get("InitCooldown", 0.0) or 0.0),
            "priority": int(sk.get("Priority", 0) or 0),
            "spCost": int(sk.get("SpCost", 0) or 0),
            "bb": _parse_bb_field(sk.get("Blackboard")),
        }

    merged_levels: list[dict[str, Any]] = []
    for entry in sorted_levels:
        lv_num = int(entry.get("Level", 0))
        ed = entry.get("EnemyData") or {}

        # Merge attributes
        cur_attrs = dict(base_attrs_map)
        for k, v in (ed.get("Attributes") or {}).items():
            if isinstance(v, dict):
                if v.get("MDefined"):
                    cur_attrs[k] = v.get("MValue")
            elif v is not None:
                cur_attrs[k] = v

        range_radius = _defined_val(ed.get("RangeRadius"), base_range_radius)
        life_reduce = _defined_val(ed.get("LifePointReduce"), base_life_reduce)

        # Merge TalentBlackboard
        cur_tbb = dict(base_talent_bb)
        cur_tbb.update(_parse_bb_field(ed.get("TalentBlackboard")))

        # Merge Skills
        cur_skills_by_low: dict[str, dict[str, Any]] = {
            low: {**val, "bb": dict(val["bb"])} for low, val in base_skills_by_low.items()
        }
        cur_skill_order = list(base_skills_order)
        for sk in ed.get("Skills") or []:
            pk = sk.get("PrefabKey")
            if not pk:
                continue
            low = pk.lower()
            sbb = _parse_bb_field(sk.get("Blackboard"))
            if low in cur_skills_by_low:
                merged_sk = dict(cur_skills_by_low[low])
                merged_sk["cooldown"] = float(sk.get("Cooldown", merged_sk["cooldown"]) or 0.0)
                merged_sk["initCooldown"] = float(sk.get("InitCooldown", merged_sk["initCooldown"]) or 0.0)
                merged_sk["priority"] = int(sk.get("Priority", merged_sk["priority"]) or 0)
                merged_sk["spCost"] = int(sk.get("SpCost", merged_sk["spCost"]) or 0)
                merged_bb = dict(merged_sk["bb"])
                merged_bb.update(sbb)
                merged_sk["bb"] = merged_bb
                cur_skills_by_low[low] = merged_sk
            else:
                cur_skill_order.append(low)
                cur_skills_by_low[low] = {
                    "prefabKey": pk,
                    "cooldown": float(sk.get("Cooldown", 0.0) or 0.0),
                    "initCooldown": float(sk.get("InitCooldown", 0.0) or 0.0),
                    "priority": int(sk.get("Priority", 0) or 0),
                    "spCost": int(sk.get("SpCost", 0) or 0),
                    "bb": sbb,
                }

        immunities = [lbl for field, lbl in IMMUNITY_FIELDS if bool(cur_attrs.get(field))]

        skills_dict: dict[str, dict[str, Any]] = {}
        for low in cur_skill_order:
            sk_obj = cur_skills_by_low[low]
            skills_dict[sk_obj["prefabKey"]] = {
                "cooldown": round(sk_obj["cooldown"], 3),
                "initCooldown": round(sk_obj["initCooldown"], 3),
                "priority": sk_obj["priority"],
                "spCost": sk_obj["spCost"],
                "bb": sk_obj["bb"],
            }

        merged_levels.append(
            {
                "level": lv_num,
                "attributes": {
                    "maxHp": int(round(float(cur_attrs.get("MaxHp", 0) or 0))),
                    "atk": int(round(float(cur_attrs.get("Atk", 0) or 0))),
                    "def": int(round(float(cur_attrs.get("Def", 0) or 0))),
                    "magicResistance": _num(cur_attrs.get("MagicResistance", 0.0), 0.0),
                    "moveSpeed": _num(cur_attrs.get("MoveSpeed", 0.5), 0.5),
                    "attackSpeed": _num(cur_attrs.get("AttackSpeed", 100.0), 100.0),
                    "baseAttackTime": _num(cur_attrs.get("BaseAttackTime", 1.0), 1.0),
                    "massLevel": int(round(float(cur_attrs.get("MassLevel", 0) or 0))),
                    "rangeRadius": _num(range_radius, -1.0),
                    "lifePointReduce": int(round(float(life_reduce or 1))),
                    "epResistance": _num(cur_attrs.get("EpResistance", 0.0), 0.0),
                    "epDamageResistance": _num(cur_attrs.get("EpDamageResistance", 0.0), 0.0),
                },
                "immunities": immunities,
                "talentBlackboard": cur_tbb,
                "skills": skills_dict,
            }
        )

    return merged_levels


# =============================================================================
# Boss Data Context (Extends DataContext with Enemy DB, Handbook, Boss Prefabs)
# =============================================================================

class BossDataContext(DataContext):
    def __init__(self, target_boss_ids: list[str]) -> None:
        super().__init__()
        t0 = time.time()
        edb_raw = json.loads(ENEMY_DB_PATH.read_text(encoding="utf-8"))
        enemies_raw = edb_raw.get("Enemies", edb_raw)
        if isinstance(enemies_raw, list):
            self.enemy_db: dict[str, list[dict[str, Any]]] = {
                e["Key"]: e["Value"] for e in enemies_raw
            }
        else:
            self.enemy_db = enemies_raw

        ehb_raw = json.loads(ENEMY_HANDBOOK_PATH.read_text(encoding="utf-8"))
        self.enemy_handbook: dict[str, dict[str, Any]] = ehb_raw.get("enemyData") or {}

        # Resolve per-enemy PrefabKey (some variant Bosses share a base prefab, e.g. enemy_2157_shadvr_1 -> enemy_2157_shadvr)
        self.enemy_prefab_stem: dict[str, str] = {}
        target_stems: set[str] = set()
        for eid in target_boss_ids:
            low = eid.lower()
            lvs = self.enemy_db.get(eid) or []
            pk = None
            if lvs:
                ed0 = lvs[0].get("EnemyData") or {}
                pk_obj = ed0.get("PrefabKey")
                if isinstance(pk_obj, dict) and pk_obj.get("MValue"):
                    pk = str(pk_obj["MValue"]).strip()
                elif isinstance(pk_obj, str) and pk_obj.strip():
                    pk = pk_obj.strip()
            stem = (pk or eid).lower()
            self.enemy_prefab_stem[low] = stem
            target_stems.add(stem)

        # Scan enm_pfb_*.ab container keys quickly and load ONLY the bundles matching target bosses
        self.boss_ab_paths: dict[str, Path] = {}
        for ab_path in sorted(ENEMY_PREFABS_DIR.glob("enm_pfb_*.ab")):
            env = UnityPy.load(str(ab_path))
            for k in env.container.keys():
                stem = Path(k).stem.lower()
                if stem in target_stems:
                    self.boss_ab_paths[stem] = ab_path
            if len(self.boss_ab_paths) >= len(target_stems):
                break

        self._boss_bundles_by_path: dict[Path, ParsedBundle] = {}
        print(
            f"[BossDataContext] Loaded enemy DB ({len(self.enemy_db)} enemies), "
            f"handbook ({len(self.enemy_handbook)} entries), located "
            f"{len(self.boss_ab_paths)}/{len(target_stems)} unique Boss prefabs "
            f"(for {len(target_boss_ids)} Bosses) in {time.time() - t0:.2f}s."
        )

    def get_boss_prefab(self, enemy_id: str) -> tuple[ParsedBundle | None, GameObjectNode | None]:
        low = enemy_id.lower()
        stem = self.enemy_prefab_stem.get(low, low)
        ab_path = self.boss_ab_paths.get(stem) or self.boss_ab_paths.get(low)
        if not ab_path:
            return None, None
        pb = self._boss_bundles_by_path.get(ab_path)
        if pb is None:
            pb = ParsedBundle(ab_path, self.script_map)
            self._boss_bundles_by_path[ab_path] = pb
        return pb, pb.get_prefab_by_stem(stem) or pb.get_prefab_by_stem(low)


# =============================================================================
# Boss Blueprint Compiler (Subclasses OperatorCompiler for Full Machinery Reuse)
# =============================================================================

class BossCompiler(OperatorCompiler):
    def __init__(self, ctx: BossDataContext, enemy_id: str) -> None:
        # Bypass OperatorCompiler.__init__ character_table lookup, initializing exact same fields
        self.ctx: BossDataContext = ctx
        self.char_id = enemy_id
        self.enemy_id = enemy_id
        self.char_data = {}
        self.used_range_ids: set[str] = set()
        self.buff_registry: dict[str, dict[str, Any]] = {}
        self.buff_queue = cb.deque()
        self.mode_names: list[str] = []
        self.skill_mode_links: dict[int, set[int]] = {}
        self.reborn_mode_links: set[int] = set()
        self.mode_to_mode_links: dict[int, set[int]] = {}
        self.compiled_tokens: list[dict[str, str]] = []
        self.known_token_ids: set[str] = set()

        self.handbook: dict[str, Any] = ctx.enemy_handbook.get(enemy_id) or {}
        self.boss_levels: list[dict[str, Any]] = build_merged_boss_levels(
            ctx.enemy_db.get(enemy_id) or []
        )
        # Canonical skill registry built after inspecting prefab + enemy_database
        # skill_key_low -> canonical skill index
        self.skill_key_to_idx: dict[str, int] = {}
        self.canonical_skills: list[dict[str, Any]] = []
        # Discovered EnemySkill GO instances: canonical_idx -> list[dict]
        self.skill_go_instances: dict[int, list[dict[str, Any]]] = {}
        # Root talent metadata (mapped to talent0..T-1)
        self.root_talent_gos: list[GameObjectNode] = []

    # -------------------------------------------------------------------------
    # Override register_buff to honor loadFromDB == 1 (e.g. e2c_cold)
    # -------------------------------------------------------------------------
    def register_buff(
        self,
        buff_key: str,
        buff_data: dict[str, Any] | None = None,
        scope: str = "any",
        bb_prefix: str = "",
        template_key: str | None = None,
        depth: int = 0,
    ) -> str | None:
        merged_data = buff_data
        eff_tkey = template_key
        if isinstance(buff_data, dict) and buff_data.get("loadFromDB"):
            db_entry = self.ctx.buff_db.get(buff_key) or {}
            if db_entry:
                # Merge DB definition underneath inline overrides, preferring DB templateKey & attributes when inline is stub
                merged_data = dict(db_entry)
                inline_tkey = buff_data.get("templateKey") or ""
                if inline_tkey and inline_tkey != "empty":
                    merged_data["templateKey"] = inline_tkey
                if buff_data.get("lifeTime") and float(buff_data["lifeTime"]) > 0:
                    merged_data["lifeTime"] = buff_data["lifeTime"]
                if buff_data.get("durationKey"):
                    merged_data["durationKey"] = buff_data["durationKey"]
                if buff_data.get("blackboard"):
                    merged_data["blackboard"] = buff_data["blackboard"]
                db_tkey = db_entry.get("TemplateKey") or db_entry.get("templateKey") or buff_key
                if not eff_tkey or eff_tkey == "empty":
                    eff_tkey = db_tkey
        return super().register_buff(
            buff_key,
            merged_data,
            scope=scope,
            bb_prefix=bb_prefix,
            template_key=eff_tkey,
            depth=depth,
        )

    # -------------------------------------------------------------------------
    # Override Behaviour & Ability Expansion for Boss-Specific Components
    # -------------------------------------------------------------------------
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

        if cname == "ActionToOwner":
            ev_label = ABILITY_EVENT_LABELS.get(f.get("_runActionOnEvent", 2), "OnCastStart")
            acts = parse_serialized_actions(f.get("_actions"))
            nid = gb.add_node(
                kind="ability",
                title=f"{label_for_class(cname)} ({ev_label})",
                class_name=cname,
                is_presentation=False,
                summary=f"在 {ev_label} 时对自身执行 {len(acts)} 个动作",
                pins=[{"label": "触发时机", "value": ev_label}],
                raw=f,
            )
            gb.add_edge(parent_id, nid, edge_type="exec", label=ev_label)
            if acts:
                self.expand_action_list(gb, nid, acts, edge_label="宿主动作链", scope=scope)
            return

        if cname == "BuffDuringCasting":
            nid = gb.add_node(
                kind="ability",
                title=label_for_class(cname),
                class_name=cname,
                is_presentation=False,
                summary="施放期间向自身挂载 Buff",
                raw=f,
            )
            gb.add_edge(parent_id, nid, edge_type="exec", label="OnCastStart ~ OnCastEnd")
            if isinstance(f.get("_buffs"), list) and f["_buffs"]:
                self.add_inline_buff_nodes(
                    gb, nid, f["_buffs"], edge_label="施加 Buff", scope=scope, bb_prefix=bb_prefix
                )
            return

        super()._expand_behaviour_component(
            gb,
            bundle,
            parent_id,
            comp,
            scope=scope,
            bb_prefix=bb_prefix,
            default_range_id=default_range_id,
            visited_pids=visited_pids,
            depth=depth,
        )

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
        nid = super().expand_ability_component(
            gb,
            bundle,
            parent_id,
            comp,
            edge_label=edge_label,
            scope=scope,
            default_range_id=default_range_id,
            visited_pids=visited_pids,
            depth=depth,
        )
        if not nid:
            return None

        f = comp.fields
        meta = f.get("_metadata") if isinstance(f.get("_metadata"), dict) else {}
        bb_prefix = meta.get("blackboardPrefix") or ""
        if bb_prefix and not bb_prefix.endswith("@"):
            bb_prefix = bb_prefix + "@"

        # Boss-specific inline buff field: _additiveActiveBuffs (PassiveAttachmentAbility)
        add_buffs = f.get("_additiveActiveBuffs")
        if isinstance(add_buffs, list) and add_buffs:
            self.add_inline_buff_nodes(
                gb, nid, add_buffs, edge_label="附着触发 Buff", scope=scope, bb_prefix=bb_prefix
            )

        # Boss-specific FullInspector extra actions: _extraActions (ProjectileToTileWithExtraActionsAbility)
        extra_acts = parse_serialized_actions(f.get("_extraActions"))
        if extra_acts:
            self.expand_action_list(gb, nid, extra_acts, edge_label="附加动作链", scope=scope)

        # Boss abilities often place selector/range on child GO named Selector / TileSelector
        go = bundle.get_go_tree(comp.go_path_id)
        sel_pptr = f.get("_selector")
        has_explicit_sel = isinstance(sel_pptr, dict) and bool(sel_pptr.get("m_PathID"))
        if go and not has_explicit_sel:
            for ch in go.children:
                if ch.name in ("Selector", "TileSelector", "Range"):
                    self.expand_selector_go(
                        gb, nid, ch, edge_label=f"索敌/范围 ({ch.name})", default_range_id=default_range_id
                    )

        return nid

    # -------------------------------------------------------------------------
    # RebornTalent Dedicated Expander
    # -------------------------------------------------------------------------
    def _expand_reborn_talent(
        self,
        gb: GraphBuilder,
        bundle: ParsedBundle,
        parent_id: str,
        go: GameObjectNode,
        reborn_comp: ComponentInfo,
        scope: str,
        default_range_id: str | None,
        visited: set[int],
        source_mode_idx: int | None = None,
    ) -> str:
        visited.add(reborn_comp.path_id)
        rf = reborn_comp.fields
        m_idx = rf.get("_modeIndex")
        max_cnt = rf.get("_maxRespawnCnt", 1)
        hp_ratio = rf.get("_hpRechargeRatio", 1.0)
        ab_name = rf.get("_abilityName") or ""
        use_ab = bool(rf.get("_useAbilityToHandle"))
        valid_buff = rf.get("_validWhenContainsBuff") or ""

        target_graph_id: str | None = None
        pins: list[dict[str, Any]] = []
        sum_parts: list[str] = ["生命值归零触发重生/转阶段"]

        if isinstance(max_cnt, int) and max_cnt > 0:
            pins.append({"label": "重生次数", "value": str(max_cnt)})
        if isinstance(hp_ratio, (int, float)) and hp_ratio > 0:
            pins.append({"label": "重生血量比例", "value": f"{hp_ratio:.0%}"})
        if isinstance(m_idx, int) and 0 <= m_idx < len(self.mode_names):
            mlbl = self.mode_names[m_idx]
            pins.append({"label": "切入形态", "value": f"Mode {m_idx} ({mlbl})"})
            sum_parts.append(f"切入形态 {m_idx} ({mlbl})")
            target_graph_id = f"mode_{m_idx}"
            if source_mode_idx is None:
                self.reborn_mode_links.add(m_idx)
            else:
                self.mode_to_mode_links.setdefault(source_mode_idx, set()).add(m_idx)
        if use_ab and ab_name:
            pins.append({"label": "转阶段演出能力", "value": ab_name})
            sum_parts.append(f"执行 {ab_name}")
        if valid_buff:
            pins.append({"label": "前置 Buff", "value": valid_buff})

        rnid = gb.add_node(
            kind="event",
            title=f"重生天赋：{go.name}",
            class_name="RebornTalent",
            is_presentation=False,
            summary=" · ".join(sum_parts),
            pins=pins,
            target_graph_id=target_graph_id,
            raw=rf,
        )
        gb.add_edge(parent_id, rnid, edge_type="scope", label="濒死/重生 (Reborn)")

        # Expand RebornTalent._buffs (CRITICAL: patrt_t_state_1[reborn], bsnake_t[protect], reborn_up, etc.)
        rbuffs = rf.get("_buffs") or []
        if isinstance(rbuffs, list) and rbuffs:
            self.add_inline_buff_nodes(gb, rnid, rbuffs, edge_label="重生挂载 Buff", scope=scope)

        # Expand extraRebornDataPresets if any
        for preset_idx, preset in enumerate(rf.get("_extraRebornDataPresets") or [], start=1):
            if not isinstance(preset, dict):
                continue
            pbuffs = preset.get("buffs") or preset.get("_buffs") or []
            if isinstance(pbuffs, list) and pbuffs:
                self.add_inline_buff_nodes(
                    gb, rnid, pbuffs, edge_label=f"额外重生预设 #{preset_idx} Buff", scope=scope
                )

        # Expand sibling abilities/behaviours on the same Reborn GO (e.g. AbilitySequenceGroup, ActiveAbilityWrapper, BuffToOwner)
        for c in go.components:
            if c.path_id in visited:
                continue
            if c.class_name in cb.TALENT_CLASSES or c.class_name in cb.SELECTOR_CLASSES or c.class_name in ("Enemy", "UnitMode"):
                continue
            if c.class_name == "EmptyAbility" and not c.fields.get("_buffs"):
                visited.add(c.path_id)
                continue
            if is_presentation_component(c.class_name) or c.class_name in cb.ABILITY_BEHAVIOUR_CLASSES:
                visited.add(c.path_id)
                self._expand_behaviour_component(
                    gb, bundle, rnid, c, scope=scope, default_range_id=default_range_id, visited_pids=visited
                )
            else:
                self.expand_ability_component(
                    gb, bundle, rnid, c, edge_label="重生执行能力", scope=scope, default_range_id=default_range_id, visited_pids=visited
                )

        # Expand child GOs not already expanded via composite _abilities / _wrappedAbilities
        for ch in go.children:
            for c in ch.components:
                if c.path_id in visited or c.class_name in cb.SELECTOR_CLASSES or is_presentation_component(c.class_name):
                    continue
                if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name:
                    self.expand_ability_component(
                        gb,
                        bundle,
                        rnid,
                        c,
                        edge_label=f"重生子能力 ({ch.name})",
                        scope=scope,
                        default_range_id=default_range_id,
                        visited_pids=visited,
                    )

        return rnid

    # -------------------------------------------------------------------------
    # Prefab Discovery: Modes, EnemySkills, Root Talents
    # -------------------------------------------------------------------------
    def _discover_structure(self, bundle: ParsedBundle, root_go: GameObjectNode) -> None:
        enemy_comp = next(
            (c for c in root_go.components if c.class_name == "Enemy" or "Enemy" in c.class_name or "_modes" in c.fields),
            None,
        )
        mode_refs = (enemy_comp.fields.get("_modes") or []) if enemy_comp else []

        # 1. Discover Modes in exact Enemy._modes order
        self.mode_names = []
        mode_pid_to_idx: dict[int, int] = {}
        for m_idx, mref in enumerate(mode_refs):
            mpid = mref.get("m_PathID", 0) if isinstance(mref, dict) else 0
            mcomp = bundle.get_component(mpid)
            if not mcomp:
                continue
            mgo = bundle.get_go_tree(mcomp.go_path_id)
            mname = mgo.name if mgo else f"Mode {m_idx}"
            self.mode_names.append(mname)
            if mgo:
                mode_pid_to_idx[mgo.path_id] = m_idx

        # 2. Discover ALL EnemySkill GOs across root and modes
        discovered_gos: list[dict[str, Any]] = []

        def _walk_skills(go: GameObjectNode, cur_mode_idx: int | None, cur_mode_name: str, path: str) -> None:
            if go.name in BOSS_IGNORED_GO_NAMES:
                return
            next_mode_idx = mode_pid_to_idx.get(go.path_id, cur_mode_idx)
            next_mode_name = self.mode_names[next_mode_idx] if next_mode_idx is not None else cur_mode_name
            cur_path = f"{path}/{go.name}" if path else go.name

            es_comp = next((c for c in go.components if c.class_name == "EnemySkill"), None)
            if es_comp is not None:
                raw_key = es_comp.fields.get("_key") or es_comp.fields.get("_prefabKey") or go.name
                discovered_gos.append(
                    {
                        "go": go,
                        "comp": es_comp,
                        "key": str(raw_key),
                        "modeIdx": next_mode_idx,
                        "modeName": next_mode_name,
                        "path": cur_path,
                    }
                )
            for ch in go.children:
                _walk_skills(ch, next_mode_idx, next_mode_name, cur_path)

        _walk_skills(root_go, None, "全局", "")

        # 3. Build canonical skill list: enemy_database Lv0..N order first, then any prefab-only skills
        ordered_db_keys: list[str] = []
        seen_low: set[str] = set()
        for lv in self.boss_levels:
            for sk_key in lv["skills"].keys():
                low = sk_key.lower()
                if low not in seen_low:
                    seen_low.add(low)
                    ordered_db_keys.append(sk_key)

        for item in discovered_gos:
            low = item["key"].lower()
            if low not in seen_low:
                seen_low.add(low)
                ordered_db_keys.append(item["key"])

        self.canonical_skills = []
        self.skill_key_to_idx = {}
        self.skill_go_instances = {}
        for idx, sk_key in enumerate(ordered_db_keys):
            low = sk_key.lower()
            self.skill_key_to_idx[low] = idx
            self.canonical_skills.append({"index": idx, "key": sk_key})
            self.skill_go_instances[idx] = []

        for item in discovered_gos:
            low = item["key"].lower()
            idx = self.skill_key_to_idx[low]
            self.skill_go_instances[idx].append(item)

        # 4. Discover root Talents/ (or Talent/) GOs
        self.root_talent_gos = []
        for folder_name in ("Talents", "Talent"):
            tf = root_go.find_child(folder_name)
            if tf:
                for ch in tf.children:
                    self.root_talent_gos.append(ch)

    # -------------------------------------------------------------------------
    # Step 1: Build Boss Metadata (OperatorMeta-Compatible + Boss Extensions)
    # -------------------------------------------------------------------------
    def build_meta(self) -> dict[str, Any]:
        # Always register at least "0-1" so ranges dict is never empty
        self.register_range("0-1")

        hb = self.handbook
        boss_name = hb.get("name") or self.enemy_id
        enemy_index = hb.get("enemyIndex") or "BOSS"
        description = strip_rich_tags(hb.get("description"))

        # Clean handbook abilities while preserving TITLE vs NORMAL distinction
        handbook_abilities: list[dict[str, str]] = []
        for ab in hb.get("abilityList") or []:
            if not isinstance(ab, dict):
                continue
            txt = strip_rich_tags(ab.get("text"))
            if txt:
                handbook_abilities.append(
                    {
                        "text": txt,
                        "textFormat": str(ab.get("textFormat") or "NORMAL"),
                    }
                )

        # traitBlackboards: one entry per Boss level so {{bb:trait.<key>}} resolves
        trait_bbs: list[dict[str, Any]] = [
            {
                "phase": 0,
                "level": lv["level"],
                "bb": dict(lv["talentBlackboard"]),
            }
            for lv in self.boss_levels
        ]

        # Build talents meta from root Talents/ GOs (or synthetic entry if all talents live in modes, e.g. skzjkl)
        def _build_talent_bb_for_name(tname: str, full_tbb: dict[str, Any]) -> dict[str, Any]:
            t_bb = dict(full_tbb)
            prefix = tname.lower() + "."
            for k, v in full_tbb.items():
                if k.lower().startswith(prefix):
                    stripped = k[len(prefix) :]
                    t_bb.setdefault(stripped, v)
                    if "." in stripped:
                        t_bb.setdefault(stripped.rsplit(".", 1)[-1], v)
            return t_bb

        talents_meta: list[dict[str, Any]] = []
        if self.root_talent_gos:
            # Deduplicate display names only by appending index if identical (e.g. bsnake has two Fire / two Hint)
            for idx, tgo in enumerate(self.root_talent_gos):
                is_reborn = any(c.class_name == "RebornTalent" for c in tgo.components)
                t_label = f"{tgo.name}（重生转阶段）" if is_reborn else tgo.name
                cands = []
                for lv in self.boss_levels:
                    cands.append(
                        {
                            "phase": 0,
                            "potential": lv["level"],
                            "description": f"Boss Lv.{lv['level']} 天赋参数 ({tgo.name})",
                            "bb": _build_talent_bb_for_name(tgo.name, lv["talentBlackboard"]),
                        }
                    )
                talents_meta.append(
                    {
                        "index": idx,
                        "name": t_label,
                        "isHidden": False,
                        "candidates": cands,
                    }
                )
        else:
            # Bosses like skzjkl store talents inside Modes/*/Body/Talents; expose a unified talent0 entry
            cands = []
            for lv in self.boss_levels:
                cands.append(
                    {
                        "phase": 0,
                        "potential": lv["level"],
                        "description": f"Boss Lv.{lv['level']} 全形态天赋黑板参数",
                        "bb": dict(lv["talentBlackboard"]),
                    }
                )
            talents_meta.append(
                {
                    "index": 0,
                    "name": "全形态天赋参数",
                    "isHidden": False,
                    "candidates": cands,
                }
            )

        # Build skills meta: one entry per canonical EnemySkill with levels 1..len(bossLevels)
        skills_meta: list[dict[str, Any]] = []
        for sk in self.canonical_skills:
            sk_idx = sk["index"]
            sk_key = sk["key"]
            sk_low = sk_key.lower()
            insts = self.skill_go_instances.get(sk_idx) or []
            mode_tags = list(dict.fromkeys(it["modeName"] for it in insts if it.get("modeName")))
            mode_hint = f"触发形态：{' / '.join(mode_tags)}" if mode_tags else "常驻 Boss 技能"

            levels_out = []
            for lv_i, lv in enumerate(self.boss_levels, start=1):
                # Match case-insensitively inside lv["skills"]
                sk_lv_data = None
                for k_db, v_db in lv["skills"].items():
                    if k_db.lower() == sk_low:
                        sk_lv_data = v_db
                        break
                if sk_lv_data is None:
                    sk_lv_data = {"cooldown": 0.0, "initCooldown": 0.0, "priority": 0, "spCost": 0, "bb": {}}

                merged_bb = dict(lv["talentBlackboard"])
                merged_bb.update(sk_lv_data["bb"])
                # Also expose stripped suffix for dot-prefixed keys like frstar2_s.atk_scale
                for k_bb, v_bb in list(sk_lv_data["bb"].items()):
                    if "." in k_bb:
                        merged_bb.setdefault(k_bb.rsplit(".", 1)[-1], v_bb)

                cd_val = sk_lv_data["cooldown"]
                init_cd_val = sk_lv_data["initCooldown"]
                pri_val = sk_lv_data["priority"]
                sp_val = sk_lv_data["spCost"]
                cd_desc = (
                    f"初始冷却 {init_cd_val:g}s · 冷却 {cd_val:g}s · 优先级 {pri_val}"
                    + (f" · SP {sp_val}" if sp_val else "")
                    + f" · {mode_hint}"
                )
                levels_out.append(
                    {
                        "level": lv_i,
                        "spCost": sp_val,
                        "initSp": int(round(init_cd_val)) if float(init_cd_val).is_integer() else round(init_cd_val, 2),
                        "duration": cd_val,
                        "cooldown": cd_val,
                        "initCooldown": init_cd_val,
                        "priority": pri_val,
                        "rangeId": None,
                        "description": cd_desc,
                        "bb": merged_bb,
                    }
                )

            top_lv = levels_out[-1] if levels_out else {"cooldown": 0, "spCost": 0}
            sp_type = "技力触发" if top_lv.get("spCost") else "冷却触发"
            skill_type = "事件/触发器" if top_lv.get("cooldown", 0) in (0, 9999) else f"CD {top_lv['cooldown']:g}s"

            skills_meta.append(
                {
                    "index": sk_idx,
                    "id": sk_key,
                    "name": sk_key,
                    "iconId": sk_key,
                    "spType": sp_type,
                    "skillType": skill_type,
                    "levels": levels_out,
                }
            )

        return {
            "entityType": "boss",
            "id": self.enemy_id,
            "name": boss_name,
            "appellation": enemy_index,
            "profession": "BOSS",
            "subProfessionId": "boss",
            "rarity": 6,
            "description": description,
            "bossHandbookAbilities": handbook_abilities,
            "bossLevels": self.boss_levels,
            "traitBlackboards": trait_bbs,
            "talents": talents_meta,
            "skills": skills_meta,
            "equips": [],
            "tokens": [],
        }

    # -------------------------------------------------------------------------
    # Step 2: Compile Boss Mode Subgraphs (mode_0..K)
    # -------------------------------------------------------------------------
    def compile_modes(
        self,
        bundle: ParsedBundle,
        root_go: GameObjectNode,
        meta: dict[str, Any],
        default_range_id: str | None,
    ) -> list[dict[str, Any]]:
        enemy_comp = next(
            (c for c in root_go.components if c.class_name == "Enemy" or "Enemy" in c.class_name or "_modes" in c.fields),
            None,
        )
        mode_refs = (enemy_comp.fields.get("_modes") or []) if enemy_comp else []
        mode_graphs: list[dict[str, Any]] = []

        skill_meta_by_idx = {s["index"]: s for s in meta["skills"]}

        for m_idx, mref in enumerate(mode_refs):
            mpid = mref.get("m_PathID", 0) if isinstance(mref, dict) else 0
            mcomp = bundle.get_component(mpid)
            if not mcomp:
                continue
            mgo = bundle.get_go_tree(mcomp.go_path_id)
            mname = mgo.name if mgo else f"Mode {m_idx}"

            gb = GraphBuilder(
                graph_id=f"mode_{m_idx}",
                category="mode",
                label=f"形态 {m_idx}：{mname}",
                sublabel="普攻、形态天赋与本形态技能入口",
                skill_index=None,
            )
            mf = mcomp.fields
            root_nid = gb.add_node(
                kind="event",
                title=f"形态 {m_idx}：{mname}",
                class_name="UnitMode",
                is_presentation=False,
                summary=f"UnitMode[{m_idx}] · Boss {mname} 形态攻击、常驻能力与专属技能",
                range_id=default_range_id,
                raw=mf,
            )

            visited: set[int] = set()

            # 1. _attack & _combat (deduplicate if pointing to the exact same component PathID)
            atk_pid = (mf.get("_attack") or {}).get("m_PathID", 0) if isinstance(mf.get("_attack"), dict) else 0
            cmb_pid = (mf.get("_combat") or {}).get("m_PathID", 0) if isinstance(mf.get("_combat"), dict) else 0
            if atk_pid and atk_pid == cmb_pid:
                acomp = bundle.get_component(atk_pid)
                if acomp:
                    self.expand_ability_component(
                        gb, bundle, root_nid, acomp, edge_label="攻击/战斗 (Attack & Combat)", scope="trait", default_range_id=default_range_id, visited_pids=visited
                    )
            else:
                if atk_pid:
                    acomp = bundle.get_component(atk_pid)
                    if acomp:
                        self.expand_ability_component(
                            gb, bundle, root_nid, acomp, edge_label="远程/索敌攻击 (Attack)", scope="trait", default_range_id=default_range_id, visited_pids=visited
                        )
                if cmb_pid:
                    ccomp = bundle.get_component(cmb_pid)
                    if ccomp:
                        self.expand_ability_component(
                            gb, bundle, root_nid, ccomp, edge_label="近战/阻挡战斗 (Combat)", scope="trait", default_range_id=default_range_id, visited_pids=visited
                        )

            # 2. _generalAbilities on UnitMode
            for idx, ref in enumerate(mf.get("_generalAbilities") or [], start=1):
                if isinstance(ref, dict) and ref.get("m_PathID"):
                    acomp = bundle.get_component(ref["m_PathID"])
                    if acomp:
                        self.expand_ability_component(
                            gb, bundle, root_nid, acomp, edge_label=f"形态通用能力 #{idx}", scope="trait", default_range_id=default_range_id, visited_pids=visited
                        )

            # 3. Traverse Mode direct children & Mode/Body children
            if mgo:
                containers = [mgo]
                body_go = mgo.find_child("Body")
                if body_go:
                    containers.append(body_go)

                linked_skill_indices: set[int] = set()

                for container in containers:
                    # 3a. GeneralAbilities folder
                    ga_go = container.find_child("GeneralAbilities")
                    if ga_go:
                        for ch in ga_go.children:
                            for c in ch.components:
                                if c.path_id in visited or c.class_name in cb.SELECTOR_CLASSES:
                                    continue
                                if is_presentation_component(c.class_name):
                                    visited.add(c.path_id)
                                    self._expand_behaviour_component(
                                        gb, bundle, root_nid, c, scope="trait", default_range_id=default_range_id, visited_pids=visited
                                    )
                                    continue
                                if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name or "Buff" in c.class_name:
                                    self.expand_ability_component(
                                        gb, bundle, root_nid, c, edge_label=f"形态能力 ({ch.name})", scope="trait", default_range_id=default_range_id, visited_pids=visited
                                    )

                    # 3b. Talents / Talent folder inside Mode or Mode/Body
                    for tf_name in ("Talents", "Talent"):
                        tf_go = container.find_child(tf_name)
                        if not tf_go:
                            continue
                        for ch in tf_go.children:
                            reborn_c = next((c for c in ch.components if c.class_name == "RebornTalent"), None)
                            if reborn_c:
                                self._expand_reborn_talent(
                                    gb,
                                    bundle,
                                    root_nid,
                                    ch,
                                    reborn_c,
                                    scope="trait",
                                    default_range_id=default_range_id,
                                    visited=visited,
                                    source_mode_idx=m_idx,
                                )
                            else:
                                t_hdr = gb.add_node(
                                    kind="flow",
                                    title=f"形态天赋：{ch.name}",
                                    class_name="Talent",
                                    is_presentation=False,
                                    summary=f"形态 {mname} 专属天赋节点 ({ch.name})",
                                )
                                gb.add_edge(root_nid, t_hdr, edge_type="scope", label=f"形态天赋 ({ch.name})")
                                self._expand_talent_go_contents(
                                    gb, bundle, t_hdr, ch, scope="trait", default_range_id=default_range_id, visited=visited, edge_prefix="挂载能力"
                                )

                    # 3c. Skills folder inside Mode or Mode/Body -> link to skill_j graph!
                    sk_folder = container.find_child("Skills")
                    if sk_folder:
                        for ch in sk_folder.children:
                            es_comp = next((c for c in ch.components if c.class_name == "EnemySkill"), None)
                            if not es_comp:
                                continue
                            raw_k = str(es_comp.fields.get("_key") or es_comp.fields.get("_prefabKey") or ch.name)
                            sk_idx = self.skill_key_to_idx.get(raw_k.lower())
                            if sk_idx is None or sk_idx in linked_skill_indices:
                                continue
                            linked_skill_indices.add(sk_idx)
                            sk_m = skill_meta_by_idx[sk_idx]
                            top_lv = sk_m["levels"][-1] if sk_m["levels"] else {}
                            sk_pins = [
                                {"label": "初始冷却", "value": f"{top_lv.get('initCooldown', 0):g}s"},
                                {"label": "冷却时间", "value": f"{top_lv.get('cooldown', 0):g}s"},
                                {"label": "优先级", "value": str(top_lv.get("priority", 0))},
                            ]
                            if top_lv.get("spCost"):
                                sk_pins.append({"label": "SP 消耗", "value": str(top_lv["spCost"])})
                            snid = gb.add_node(
                                kind="event",
                                title=f"技能 {sk_idx + 1}：{sk_m['name']}",
                                class_name="EnemySkill",
                                is_presentation=False,
                                summary=f"本形态可释放技能 · {top_lv.get('description', '')}",
                                pins=sk_pins,
                                target_graph_id=f"skill_{sk_idx}",
                                raw=es_comp.fields,
                            )
                            gb.add_edge(root_nid, snid, edge_type="scope", label=f"形态技能 #{sk_idx + 1}")

                    # 3d. Direct unvisited ability children on Mode or Body (e.g. EffectAura, SleepImmune)
                    for ch in container.children:
                        if ch.name in ("Body", "Talents", "Talent", "Skills", "GeneralAbilities", "Attack", "Combat") or ch.name in BOSS_IGNORED_GO_NAMES:
                            continue
                        for c in ch.components:
                            if c.path_id in visited or c.class_name in cb.SELECTOR_CLASSES or c.class_name in cb.ABILITY_BEHAVIOUR_CLASSES:
                                continue
                            if is_presentation_component(c.class_name):
                                visited.add(c.path_id)
                                self._expand_behaviour_component(
                                    gb, bundle, root_nid, c, scope="trait", default_range_id=default_range_id, visited_pids=visited
                                )
                                continue
                            if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name or "Buff" in c.class_name:
                                self.expand_ability_component(
                                    gb, bundle, root_nid, c, edge_label=f"形态挂载 ({ch.name})", scope="trait", default_range_id=default_range_id, visited_pids=visited
                                )

                # 4. Presentation hooker on UnitMode GO (e.g. SimpleUnitAnimatorHooker)
                for sib in mgo.components:
                    if sib.path_id != mcomp.path_id and sib.path_id not in visited and is_presentation_component(sib.class_name):
                        visited.add(sib.path_id)
                        self._expand_behaviour_component(gb, bundle, root_nid, sib, scope="trait", visited_pids=visited)

            mode_graphs.append(gb.to_dict())

        return mode_graphs

    # -------------------------------------------------------------------------
    # Step 3: Compile Boss Talents & CommonAbilities Subgraph (talents)
    # -------------------------------------------------------------------------
    def compile_talents(
        self,
        bundle: ParsedBundle,
        root_go: GameObjectNode,
        meta: dict[str, Any],
        default_range_id: str | None,
    ) -> dict[str, Any]:
        gb = GraphBuilder(
            graph_id="talents",
            category="talent",
            label="天赋、重生与常驻能力",
            sublabel="Boss 天赋、转阶段重生逻辑及全局常驻能力",
            skill_index=None,
        )
        top_lv = self.boss_levels[-1] if self.boss_levels else {}
        top_attrs = top_lv.get("attributes") or {}
        top_immunes = top_lv.get("immunities") or []

        root_pins: list[dict[str, Any]] = []
        if top_attrs:
            root_pins.append({"label": "最大生命", "value": str(top_attrs.get("maxHp", 0))})
            root_pins.append({"label": "攻击/防御/法抗", "value": f"{top_attrs.get('atk', 0)} / {top_attrs.get('def', 0)} / {top_attrs.get('magicResistance', 0)}"})
        if top_immunes:
            root_pins.append({"label": "异常免疫", "value": "、".join(top_immunes[:6])})

        root_nid = gb.add_node(
            kind="event",
            title=f"{meta['name']} · 登场与常驻机制",
            class_name="Enemy",
            is_presentation=False,
            summary=meta["description"] or "Boss 登场时挂载的全部天赋、重生机制与常驻能力",
            pins=root_pins,
            range_id=default_range_id,
        )

        visited: set[int] = set()
        skill_meta_by_idx = {s["index"]: s for s in meta["skills"]}
        linked_common_skills: set[int] = set()

        # 1. Root Talents/* GOs (including RebornTalent!)
        for idx, tgo in enumerate(self.root_talent_gos):
            t_scope = f"talent{idx}"
            reborn_c = next((c for c in tgo.components if c.class_name == "RebornTalent"), None)
            if reborn_c:
                self._expand_reborn_talent(
                    gb,
                    bundle,
                    root_nid,
                    tgo,
                    reborn_c,
                    scope=t_scope,
                    default_range_id=default_range_id,
                    visited=visited,
                    source_mode_idx=None,
                )
            else:
                # Extract matching blackboard keys for pins
                top_tbb = (meta["talents"][idx]["candidates"][-1]["bb"] if idx < len(meta["talents"]) and meta["talents"][idx]["candidates"] else {})
                prefix = tgo.name.lower() + "."
                own_keys = [k[len(prefix) :] for k in top_tbb.keys() if k.lower().startswith(prefix)]
                t_pins = [
                    {"label": k, "value": bb_placeholder(t_scope, k), "bbKey": k, "scope": t_scope}
                    for k in own_keys[:5]
                ]
                t_nid = gb.add_node(
                    kind="event",
                    title=f"天赋：{tgo.name}",
                    class_name="Talent",
                    is_presentation=False,
                    summary=f"Boss 常驻天赋节点 ({tgo.name})",
                    pins=t_pins,
                )
                gb.add_edge(root_nid, t_nid, edge_type="scope", label=f"天赋 ({tgo.name})")
                self._expand_talent_go_contents(
                    gb, bundle, t_nid, tgo, scope=t_scope, default_range_id=default_range_id, visited=visited
                )

        # 2. Enemy._commonAbilities
        enemy_comp = next(
            (c for c in root_go.components if c.class_name == "Enemy" or "Enemy" in c.class_name or "_modes" in c.fields),
            None,
        )
        if enemy_comp and enemy_comp.fields.get("_commonAbilities"):
            for idx, ref in enumerate(enemy_comp.fields["_commonAbilities"], start=1):
                if isinstance(ref, dict) and ref.get("m_PathID"):
                    ac = bundle.get_component(ref["m_PathID"])
                    if not ac or ac.path_id in visited:
                        continue
                    ago = bundle.get_go_tree(ac.go_path_id)
                    if ago and any(c.class_name == "EnemySkill" for c in ago.components):
                        self._link_common_skill_node(gb, root_nid, ago, skill_meta_by_idx, linked_common_skills)
                        for c in ago.components:
                            visited.add(c.path_id)
                    else:
                        self.expand_ability_component(
                            gb,
                            bundle,
                            root_nid,
                            ac,
                            edge_label=f"常驻能力 ({ago.name if ago else f'#{idx}'})",
                            scope="trait",
                            default_range_id=default_range_id,
                            visited_pids=visited,
                        )

        # 3. CommonAbilities / CommonAbility folders (linking EnemySkill GOs to skill_*, expanding non-skills)
        for ca_name in ("CommonAbilities", "CommonAbility"):
            ca_folder = root_go.find_child(ca_name)
            if not ca_folder:
                continue
            for ch in ca_folder.children:
                if any(c.class_name == "EnemySkill" for c in ch.components):
                    self._link_common_skill_node(gb, root_nid, ch, skill_meta_by_idx, linked_common_skills)
                    for c in ch.components:
                        visited.add(c.path_id)
                    continue
                for c in ch.components:
                    if c.path_id in visited or c.class_name in cb.SELECTOR_CLASSES or c.class_name in cb.ABILITY_BEHAVIOUR_CLASSES:
                        continue
                    if is_presentation_component(c.class_name):
                        visited.add(c.path_id)
                        self._expand_behaviour_component(gb, bundle, root_nid, c, scope="trait", visited_pids=visited)
                        continue
                    self.expand_ability_component(
                        gb,
                        bundle,
                        root_nid,
                        c,
                        edge_label=f"常驻能力 ({ch.name})",
                        scope="trait",
                        default_range_id=default_range_id,
                        visited_pids=visited,
                    )

        # 4. Any stray root direct ability children (e.g. frstar2/SleepImmune if not in _commonAbilities)
        for ch in root_go.children:
            if ch.name in ("Modes", "Talents", "Talent", "CommonAbilities", "CommonAbility", "Skills") or ch.name in BOSS_IGNORED_GO_NAMES:
                continue
            for c in ch.components:
                if c.path_id in visited or c.class_name in cb.SELECTOR_CLASSES or is_presentation_component(c.class_name):
                    continue
                if "Ability" in c.class_name or "Buff" in c.class_name:
                    self.expand_ability_component(
                        gb, bundle, root_nid, c, edge_label=f"常驻挂载 ({ch.name})", scope="trait", default_range_id=default_range_id, visited_pids=visited
                    )

        return gb.to_dict()

    def _link_common_skill_node(
        self,
        gb: GraphBuilder,
        root_nid: str,
        go: GameObjectNode,
        skill_meta_by_idx: dict[int, dict[str, Any]],
        linked_set: set[int],
    ) -> None:
        es_comp = next((c for c in go.components if c.class_name == "EnemySkill"), None)
        raw_k = str((es_comp.fields.get("_key") if es_comp else None) or go.name)
        sk_idx = self.skill_key_to_idx.get(raw_k.lower())
        if sk_idx is None or sk_idx in linked_set:
            return
        linked_set.add(sk_idx)
        sk_m = skill_meta_by_idx[sk_idx]
        top_lv = sk_m["levels"][-1] if sk_m["levels"] else {}
        snid = gb.add_node(
            kind="event",
            title=f"全局技能 {sk_idx + 1}：{sk_m['name']}",
            class_name="EnemySkill",
            is_presentation=False,
            summary=f"全局常驻技能 · {top_lv.get('description', '')}",
            pins=[
                {"label": "初始冷却", "value": f"{top_lv.get('initCooldown', 0):g}s"},
                {"label": "冷却时间", "value": f"{top_lv.get('cooldown', 0):g}s"},
                {"label": "优先级", "value": str(top_lv.get("priority", 0))},
            ],
            target_graph_id=f"skill_{sk_idx}",
            raw=es_comp.fields if es_comp else {},
        )
        gb.add_edge(root_nid, snid, edge_type="scope", label=f"全局技能 #{sk_idx + 1}")

    # -------------------------------------------------------------------------
    # Step 4: Compile Boss Skill Subgraphs (skill_0..M)
    # -------------------------------------------------------------------------
    def compile_skills(
        self,
        bundle: ParsedBundle,
        meta: dict[str, Any],
        default_range_id: str | None,
    ) -> list[dict[str, Any]]:
        skill_graphs: list[dict[str, Any]] = []

        for sk in meta["skills"]:
            sk_idx = sk["index"]
            sk_key = sk["name"]
            top_lv = sk["levels"][-1] if sk["levels"] else {}
            insts = self.skill_go_instances.get(sk_idx) or []
            mode_tags = list(dict.fromkeys(it["modeName"] for it in insts if it.get("modeName")))

            gb = GraphBuilder(
                graph_id=f"skill_{sk_idx}",
                category="skill",
                label=f"技能 {sk_idx + 1}：{sk_key}",
                sublabel=f"{sk['spType']} · {sk['skillType']}" + (f" · {'/'.join(mode_tags)}" if mode_tags else ""),
                skill_index=sk_idx,
            )

            pins: list[dict[str, Any]] = [
                {"label": "初始冷却", "value": f"{top_lv.get('initCooldown', 0):g}s"},
                {"label": "冷却时间", "value": f"{top_lv.get('cooldown', 0):g}s"},
                {"label": "优先级", "value": str(top_lv.get("priority", 0))},
                {"label": "SP 消耗", "value": str(top_lv.get("spCost", 0))},
            ]
            # Add skill-own blackboard pins (from boss_levels[-1]["skills"])
            own_sk_bb: dict[str, Any] = {}
            if self.boss_levels:
                for k_db, v_db in self.boss_levels[-1]["skills"].items():
                    if k_db.lower() == sk_key.lower():
                        own_sk_bb = v_db.get("bb") or {}
                        break
            for bk in list(own_sk_bb.keys())[:5]:
                pins.append({"label": bk, "value": bb_placeholder("skill", bk), "bbKey": bk, "scope": "skill"})

            first_es_fields = insts[0]["comp"].fields if insts else {}
            sum_parts = [top_lv.get("description", "")]
            if first_es_fields.get("_ignoreSilence"):
                sum_parts.append("无视沉默")
            if first_es_fields.get("_immuneStunWhenAffecting"):
                sum_parts.append("施放时免晕")
            if first_es_fields.get("_maxTriggerTime", -1) not in (0, -1, None):
                sum_parts.append(f"最多触发 {first_es_fields['_maxTriggerTime']} 次")

            root_nid = gb.add_node(
                kind="event",
                title=f"技能 {sk_idx + 1}：{sk_key}",
                class_name="EnemySkill",
                is_presentation=False,
                summary=" · ".join(p for p in sum_parts if p),
                pins=pins,
                range_id=top_lv.get("rangeId"),
                raw=first_es_fields,
            )

            switched_modes: set[int] = set()
            multi_inst = len(insts) > 1

            for inst_i, inst in enumerate(insts, start=1):
                sgo: GameObjectNode = inst["go"]
                es_comp: ComponentInfo = inst["comp"]
                m_idx = inst["modeIdx"]
                m_name = inst["modeName"]

                if multi_inst:
                    main_ab = next(
                        (
                            c
                            for c in sgo.components
                            if c.class_name != "EnemySkill"
                            and c.class_name not in cb.SELECTOR_CLASSES
                            and c.class_name not in cb.ABILITY_BEHAVIOUR_CLASSES
                            and not is_presentation_component(c.class_name)
                        ),
                        None,
                    )
                    alias = ((main_ab.fields.get("_metadata") or {}).get("namedAsAlias") if main_ab else "") or (
                        main_ab.class_name if main_ab else sgo.name
                    )
                    b_title = f"形态 {m_name} 实例 #{inst_i} ({alias})"
                    branch_nid = gb.add_node(
                        kind="flow",
                        title=b_title,
                        class_name="EnemySkill",
                        is_presentation=False,
                        summary=f"路径 {inst['path']}",
                        target_graph_id=f"mode_{m_idx}" if m_idx is not None else None,
                        raw=es_comp.fields,
                    )
                    gb.add_edge(root_nid, branch_nid, edge_type="scope", label=f"形态 {m_name}")
                    parent_nid = branch_nid
                else:
                    parent_nid = root_nid

                visited: set[int] = {es_comp.path_id}

                # 1. Trigger selector referenced by EnemySkill._trigger
                trig_pptr = es_comp.fields.get("_trigger")
                trig_go_pid: int | None = None
                if isinstance(trig_pptr, dict) and trig_pptr.get("m_PathID"):
                    tcomp = bundle.get_component(trig_pptr["m_PathID"])
                    if tcomp:
                        tgo = bundle.get_go_tree(tcomp.go_path_id)
                        if tgo:
                            trig_go_pid = tgo.path_id
                            self.expand_selector_go(gb, parent_nid, tgo, edge_label="技能触发条件", default_range_id=default_range_id)

                # 2. Abilities & Behaviours on EnemySkill GO
                for c in sgo.components:
                    if c.path_id in visited:
                        continue
                    if c.class_name in cb.SELECTOR_CLASSES:
                        continue
                    if c.class_name in cb.ABILITY_BEHAVIOUR_CLASSES or is_presentation_component(c.class_name):
                        visited.add(c.path_id)
                        self._expand_behaviour_component(
                            gb, bundle, parent_nid, c, scope="skill", default_range_id=default_range_id, visited_pids=visited
                        )
                    else:
                        self.expand_ability_component(
                            gb, bundle, parent_nid, c, edge_label="OnSkillCast", scope="skill", default_range_id=default_range_id, visited_pids=visited
                        )

                # 3. Child GOs (Triggers/Selectors not already expanded + sub-abilities)
                for ch in sgo.children:
                    if ch.path_id != trig_go_pid and (
                        ch.name in ("Trigger", "Selector", "TileSelector")
                        or any(c.class_name in cb.SELECTOR_CLASSES for c in ch.components)
                    ):
                        self.expand_selector_go(gb, parent_nid, ch, edge_label=f"触发/索敌 ({ch.name})", default_range_id=default_range_id)
                    for c in ch.components:
                        if c.path_id in visited or c.class_name in cb.SELECTOR_CLASSES or is_presentation_component(c.class_name):
                            continue
                        if "Ability" in c.class_name or "Attack" in c.class_name or "Heal" in c.class_name:
                            self.expand_ability_component(
                                gb, bundle, parent_nid, c, edge_label=f"子能力 ({ch.name})", scope="skill", default_range_id=default_range_id, visited_pids=visited
                            )

                # 4. Scan inline ActionNodes (e.g. ActionToOwner) & referenced BSON buffs for SwitchMode
                for c in sgo.components:
                    for af in ("_actions", "_extraActions"):
                        acts = parse_serialized_actions(c.fields.get(af))
                        if acts:
                            for mi in self._scan_switch_modes(acts):
                                if 0 <= mi < len(self.mode_names):
                                    switched_modes.add(mi)

            # Also scan all buffKeys in this skill graph for BSON SwitchMode
            already_linked_modes: set[int] = set()
            for node in gb.nodes:
                tg = node.get("targetGraphId")
                if tg and tg.startswith("mode_") and node.get("className") == "SwitchMode":
                    try:
                        already_linked_modes.add(int(tg.split("_", 1)[1]))
                    except ValueError:
                        pass
                bk = node.get("buffKey")
                if bk and bk in self.buff_registry:
                    reg = self.buff_registry[bk]
                    tkey = reg["templateKey"]
                    bb_map = extract_buff_blackboard(reg["data"])
                    doc = self.ctx.buff_bson.get(tkey)
                    if doc:
                        for mi in self._scan_switch_modes(doc, bb_map):
                            if 0 <= mi < len(self.mode_names):
                                switched_modes.add(mi)

            self.skill_mode_links[sk_idx] = set(switched_modes)
            for m_idx in sorted(switched_modes - already_linked_modes):
                m_lbl = self.mode_names[m_idx] if m_idx < len(self.mode_names) else f"Mode {m_idx}"
                mnid = gb.add_node(
                    kind="flow",
                    title=f"切形态 → 形态 {m_idx}：{m_lbl}",
                    class_name="SwitchMode",
                    is_presentation=False,
                    summary=f"技能触发切换至 UnitMode[{m_idx}] ({m_lbl})，点击进入查看该形态完整机制",
                    target_graph_id=f"mode_{m_idx}",
                )
                gb.add_edge(root_nid, mnid, edge_type="modifier", label="切换形态")

            skill_graphs.append(gb.to_dict())

        return skill_graphs

    # -------------------------------------------------------------------------
    # Step 5: Compile Boss Overview Subgraph (overview)
    # -------------------------------------------------------------------------
    def compile_overview(self, meta: dict[str, Any], default_range_id: str | None) -> dict[str, Any]:
        gb = GraphBuilder(
            graph_id="overview",
            category="overview",
            label="Boss 总览",
            sublabel="形态拓扑、转阶段与全部技能入口",
            skill_index=None,
        )
        top_lv = self.boss_levels[-1] if self.boss_levels else {}
        top_attrs = top_lv.get("attributes") or {}
        summary = (
            f"{meta['appellation']} · HP {top_attrs.get('maxHp', 0):,} / "
            f"ATK {top_attrs.get('atk', 0)} / DEF {top_attrs.get('def', 0)} / "
            f"RES {top_attrs.get('magicResistance', 0)} · "
            f"{len(self.mode_names)} 形态 · {len(meta['skills'])} 技能"
        )
        root_nid = gb.add_node(
            kind="event",
            title=f"{meta['name']} · Boss 机制总览",
            class_name="Enemy",
            is_presentation=False,
            summary=summary,
            pins=[
                {"label": "代号", "value": meta["appellation"]},
                {"label": "最高等级数", "value": str(len(self.boss_levels))},
                {"label": "形态数", "value": str(len(self.mode_names))},
                {"label": "技能数", "value": str(len(meta["skills"]))},
            ],
            range_id=default_range_id,
        )

        # Talents & CommonAbilities entry
        tal_names = [t["name"] for t in meta["talents"][:4]]
        tal_nid = gb.add_node(
            kind="ability",
            title="天赋、重生与常驻能力",
            class_name="Talent",
            is_presentation=False,
            summary=(" / ".join(tal_names)) if tal_names else "查看 Boss 天赋、重生与常驻能力",
            target_graph_id="talents",
        )
        gb.add_edge(root_nid, tal_nid, edge_type="scope", label="登场挂载")

        # Mode nodes
        mode_nids: dict[int, str] = {}
        for m_idx, mname in enumerate(self.mode_names):
            mnid = gb.add_node(
                kind="flow",
                title=f"形态 {m_idx}：{mname}",
                class_name="UnitMode",
                is_presentation=False,
                summary="初始默认形态" if m_idx == 0 else f"转阶段/技能切换形态 UnitMode[{m_idx}]",
                range_id=default_range_id if m_idx == 0 else None,
                target_graph_id=f"mode_{m_idx}",
            )
            mode_nids[m_idx] = mnid
            if m_idx == 0:
                gb.add_edge(root_nid, mnid, edge_type="exec", label="初始形态")
            else:
                gb.add_edge(root_nid, mnid, edge_type="scope", label=f"阶段形态 {m_idx}")

        # Reborn transitions on overview
        for m_dst in sorted(self.reborn_mode_links):
            if m_dst in mode_nids:
                gb.add_edge(tal_nid, mode_nids[m_dst], edge_type="modifier", label="重生切形态")
        for m_src, dsts in sorted(self.mode_to_mode_links.items()):
            for m_dst in sorted(dsts):
                if m_src in mode_nids and m_dst in mode_nids and m_src != m_dst:
                    gb.add_edge(mode_nids[m_src], mode_nids[m_dst], edge_type="modifier", label="重生切形态")

        # Skill nodes + SwitchMode links
        for sk in meta["skills"]:
            sk_idx = sk["index"]
            top_sk = sk["levels"][-1] if sk["levels"] else {}
            snid = gb.add_node(
                kind="event",
                title=f"技能 {sk_idx + 1}：{sk['name']}",
                class_name="EnemySkill",
                is_presentation=False,
                summary=top_sk.get("description", ""),
                pins=[
                    {"label": "初始冷却", "value": f"{top_sk.get('initCooldown', 0):g}s"},
                    {"label": "冷却", "value": f"{top_sk.get('cooldown', 0):g}s"},
                    {"label": "优先级", "value": str(top_sk.get("priority", 0))},
                ],
                target_graph_id=f"skill_{sk_idx}",
            )
            gb.add_edge(root_nid, snid, edge_type="scope", label=f"技能 {sk_idx + 1}")
            for m_idx in sorted(self.skill_mode_links.get(sk_idx, set())):
                if m_idx in mode_nids:
                    gb.add_edge(snid, mode_nids[m_idx], edge_type="modifier", label="切换形态")

        return gb.to_dict()

    # -------------------------------------------------------------------------
    # Top-Level Compile Orchestration
    # -------------------------------------------------------------------------
    def compile(self) -> dict[str, Any]:
        bundle, root_go = self.ctx.get_boss_prefab(self.enemy_id)
        if not bundle or not root_go:
            raise FileNotFoundError(f"Boss prefab not found for {self.enemy_id}")

        self._discover_structure(bundle, root_go)
        meta = self.build_meta()
        default_range_id = self.register_range("0-1")

        mode_graphs = self.compile_modes(bundle, root_go, meta, default_range_id)
        talents_graph = self.compile_talents(bundle, root_go, meta, default_range_id)
        skill_graphs = self.compile_skills(bundle, meta, default_range_id)
        overview_graph = self.compile_overview(meta, default_range_id)

        # Ensure any valid buffKey set directly on graph nodes is registered before compiling buffSubgraphs
        all_graphs = [overview_graph] + mode_graphs + [talents_graph] + skill_graphs
        for g in all_graphs:
            for n in g["nodes"]:
                bk = n.get("buffKey")
                if self._is_valid_buff_key(bk) and bk not in self.buff_registry:
                    self.register_buff(bk, None, scope="any", template_key=bk, depth=0)

        buff_subgraphs = self.compile_buff_subgraphs()

        # Build ranges dict matching SCHEMA.md
        ranges_out: dict[str, list[dict[str, int]]] = {}
        for rid in sorted(self.used_range_ids):
            r_obj = self.ctx.ranges.get(rid)
            if r_obj and isinstance(r_obj.get("grids"), list):
                ranges_out[rid] = [{"row": int(g["row"]), "col": int(g["col"])} for g in r_obj["grids"]]

        # Strip any dangling targetGraphId (identical safety guarantee as compile_blueprints.py)
        valid_graph_ids = {g["id"] for g in all_graphs}
        for g in all_graphs:
            for n in g["nodes"]:
                if n.get("targetGraphId") and n["targetGraphId"] not in valid_graph_ids:
                    n["targetGraphId"] = None
        for b in buff_subgraphs.values():
            for n in b.get("nodes") or []:
                if n.get("targetGraphId") and n["targetGraphId"] not in valid_graph_ids:
                    n["targetGraphId"] = None

        buff_xrefs = self.build_buff_xrefs(all_graphs, buff_subgraphs)

        # Double-check any buffKey on buff_subgraphs nodes also exists in buff_subgraphs
        for b in list(buff_subgraphs.values()):
            for n in b.get("nodes") or []:
                bk = n.get("buffKey")
                if self._is_valid_buff_key(bk) and bk not in buff_subgraphs:
                    buff_subgraphs[bk] = self._synthesize_marker_buff_subgraph(bk)

        return {
            "meta": meta,
            "ranges": ranges_out,
            "graphs": all_graphs,
            "buffSubgraphs": buff_subgraphs,
            "buffXrefs": buff_xrefs,
        }


# =============================================================================
# CLI Entrypoint
# =============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(description="Compile Arknights Boss blueprint IR JSONs.")
    parser.add_argument(
        "--bosses",
        nargs="*",
        default=None,
        help="List of Boss enemy IDs to compile (default: 7 iconic Bosses).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Compile all enemyLevel == 'BOSS' entries in enemy_handbook_table.json.",
    )
    parser.add_argument("--out-dir", type=Path, default=OUT_DATA_DIR, help="Output data directory.")
    args = parser.parse_args()

    if args.all:
        ehb_raw = json.loads(ENEMY_HANDBOOK_PATH.read_text(encoding="utf-8"))
        hb_data = ehb_raw.get("enemyData") or {}
        boss_ids = sorted(k for k, v in hb_data.items() if v.get("enemyLevel") == "BOSS")
    elif args.bosses:
        boss_ids = list(args.bosses)
    else:
        boss_ids = list(TARGET_BOSSES)
    ctx = BossDataContext(boss_ids)

    ops_dir = args.out_dir / "operators"
    ops_dir.mkdir(parents=True, exist_ok=True)

    new_boss_index_entries: list[dict[str, Any]] = []
    t_start = time.time()

    for eid in boss_ids:
        t0 = time.time()
        compiler = BossCompiler(ctx, eid)
        bp = compiler.compile()
        out_path = ops_dir / f"{eid}.json"
        out_path.write_text(json.dumps(bp, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        m = bp["meta"]
        total_nodes = sum(len(g["nodes"]) for g in bp["graphs"])
        total_edges = sum(len(g["edges"]) for g in bp["graphs"])
        buff_nodes = sum(len(b["nodes"]) for b in bp["buffSubgraphs"].values())
        total_xrefs = sum(len(v) for v in bp["buffXrefs"].values())
        mode_count = sum(1 for g in bp["graphs"] if g["category"] == "mode")
        skill_count = sum(1 for g in bp["graphs"] if g["category"] == "skill")

        new_boss_index_entries.append(
            {
                "id": m["id"],
                "entityType": "boss",
                "name": m["name"],
                "appellation": m["appellation"],
                "profession": m["profession"],
                "subProfessionId": m["subProfessionId"],
                "rarity": m["rarity"],
                "skills": [{"id": s["id"], "name": s["name"]} for s in m["skills"]],
                "equips": [],
                "tokens": [],
                "nodeCount": total_nodes,
                "buffCount": len(bp["buffSubgraphs"]),
            }
        )
        print(
            f"[OK] {eid} ({m['name']} / {m['appellation']}): "
            f"graphs={len(bp['graphs'])} (modes={mode_count}, skills={skill_count}), "
            f"nodes={total_nodes} / edges={total_edges}, "
            f"buffs={len(bp['buffSubgraphs'])} (nodes={buff_nodes}), "
            f"xrefs={total_xrefs} across {len(bp['buffXrefs'])} keys, "
            f"levels={len(m['bossLevels'])}, ranges={len(bp['ranges'])} ({time.time() - t0:.2f}s)"
        )

    # Idempotently merge compiled Boss entries into public/data/index.json (preserving all existing operators)
    index_path = args.out_dir / "index.json"
    if index_path.exists():
        index_doc = json.loads(index_path.read_text(encoding="utf-8"))
    else:
        index_doc = {"version": ctx.version, "operators": []}

    existing_ops = index_doc.get("operators") or []
    new_by_id = {e["id"]: e for e in new_boss_index_entries}
    merged_ops: list[dict[str, Any]] = []
    seen_new: set[str] = set()
    for op in existing_ops:
        oid = op.get("id")
        if oid in new_by_id:
            merged_ops.append(new_by_id[oid])
            seen_new.add(oid)
        else:
            merged_ops.append(op)
    for e in new_boss_index_entries:
        if e["id"] not in seen_new:
            merged_ops.append(e)
    index_doc["operators"] = merged_ops
    index_path.write_text(json.dumps(index_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[DONE] Compiled {len(new_boss_index_entries)} Bosses in {time.time() - t_start:.2f}s -> "
        f"{index_path} (total {len(index_doc['operators'])} entries: "
        f"{sum(1 for x in index_doc['operators'] if x.get('entityType') != 'boss')} operators + "
        f"{sum(1 for x in index_doc['operators'] if x.get('entityType') == 'boss')} bosses)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
