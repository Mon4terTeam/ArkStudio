"""3-layer Arknights 2.8.01 2-player real-time Co-op (`CooperateGameMode`) launcher.

Architecture (cleanly decoupled for local MVP, custom maps/packs, and future centralized servers):
  1. ``CooperatePlayerDescriptor`` / ``CooperateMatchDescriptor``:
     Pure serializable room descriptor (stage / custom_level / custom_map, seed, pack_ids,
     players & squads, shared_cost / shared_deploy_limit / character_limit flags) — ready to be
     served directly as ``/join-info`` JSON by a centralized room server.
  2. ``build_cooperate_battle_spec(descriptor, *, player_uid=..., server_address=...)``:
     Pure client-side ``BattleSpec`` builder identical for local relay and remote servers.
  3. ``CooperateLocalSession``:
     Thin local 2-client harness composing ``CooperateRelayServer`` +
     ``build_cooperate_battle_spec`` + 2 isolated ``ArkStudioPlayer.exe`` worker slots
     (``slot_p1="coop_p1"``, ``slot_p2="coop_p2"``), with concurrent startup so neither
     client deadlocks waiting for its partner during lockstep handshake.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
import copy
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
import time
from typing import Any

from arkbattle._runtime_bridge import STATE, ResourceLayout
from arkbattle.client_tables import load_material_catalog, load_stage_index
from arkbattle.cooperate.server import (
    CooperateCardSpec,
    CooperateRelayConfig,
    CooperateRelayServer,
)
from arkbattle.dev_channel import DevChannelClient, pick_free_port
from arkbattle.prepare import (
    BattleSpec,
    prepare_battle_config,
    resolve_battle_spec_packs,
)
from arkbattle.sandbox import (
    extract_custom_operator_defs,
    resolve_operator_or_custom,
    resolve_stage_spec,
)
from arkbattle.session import BattleSession, _default_lp_threads
from arkbattle.wine_runner import PlayerLaunchSpec, PlayerProcessHandle, spawn_player


DEFAULT_COOP_STAGE: str = "HS-8"
DEFAULT_P1_OPERATORS: tuple[str, ...] = ("桃金娘", "山", "塞雷娅", "艾雅法拉")
DEFAULT_P2_OPERATORS: tuple[str, ...] = ("伊内丝", "玛恩纳", "纯烬艾雅法拉", "能天使")


# ---------------------------------------------------------------------------
# Layer 1: Pure serializable room descriptor
# ---------------------------------------------------------------------------


@dataclass
class CooperatePlayerDescriptor:
    """Participant identity and declarative squad in a 2-player Co-op room."""

    uid: str
    nick: str
    side: int  # 1 = Player 1, 2 = Player 2
    operators: list[str | dict[str, Any]] = field(default_factory=list)
    avatar_type: str = "ICON"
    avatar_id: str = ""

    def resolved_avatar_id(self) -> str:
        clean = str(self.avatar_id or "").strip()
        if clean:
            return clean
        return "avatar_def_02" if int(self.side) == 2 else "avatar_def_01"

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": str(self.uid),
            "nick": str(self.nick),
            "side": int(self.side),
            "operators": copy.deepcopy(self.operators),
            "avatar_type": str(self.avatar_type or "ICON").strip() or "ICON",
            "avatar_id": self.resolved_avatar_id(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CooperatePlayerDescriptor:
        side = int(data.get("side", 1))
        return cls(
            uid=str(data["uid"]),
            nick=str(data.get("nick") or f"Player {side}"),
            side=side,
            operators=[copy.deepcopy(op) for op in (data.get("operators") or ())],
            avatar_type=str(data.get("avatar_type") or "ICON").strip() or "ICON",
            avatar_id=str(data.get("avatar_id") or "").strip(),
        )


def _path_to_jsonable(val: str | Path | dict[str, Any] | None) -> str | dict[str, Any] | None:
    if isinstance(val, Path):
        return str(val)
    return copy.deepcopy(val)


@dataclass
class CooperateMatchDescriptor:
    """Pure serializable room descriptor ready for local relay or remote `/join-info`."""

    stage: str = DEFAULT_COOP_STAGE
    custom_level: str | Path | dict[str, Any] | None = None
    custom_map: str | Path | dict[str, Any] | None = None
    challenge: bool = False
    six_star: bool = False
    stage_type: str | int | None = None
    scene_name: str = ""
    external_scene_bundle: str | Path | None = None
    external_dep_bundles: list[str | Path] | None = None
    custom_manifest: dict[str, Any] | None = None
    custom_manifest_path: str | Path | None = None
    pack_ids: list[str] | None = None
    rune_packages: list[dict[str, Any]] | None = None
    level_overrides: dict[str, Any] | None = None
    character_limit: int | None = None
    activity_id: str = "act2multi"
    scene_id: str = "local_coop_1"
    server_token: str = "coop_token"
    seed: int = 123456
    sync_timestamp: int = 1798588800
    shared_cost: bool = False
    shared_deploy_limit: bool = False
    players: list[CooperatePlayerDescriptor] = field(default_factory=list)
    pre_lua: str = ""
    skip_avg: bool = True
    step_duration_ms: int = 66
    check_interval_steps: int = 15

    @classmethod
    def create(
        cls,
        *,
        stage: str = DEFAULT_COOP_STAGE,
        custom_level: str | Path | dict[str, Any] | None = None,
        custom_map: str | Path | dict[str, Any] | None = None,
        p1_operators: Sequence[str | dict[str, Any]] = DEFAULT_P1_OPERATORS,
        p2_operators: Sequence[str | dict[str, Any]] = DEFAULT_P2_OPERATORS,
        p1_uid: str = "100001",
        p2_uid: str = "100002",
        p1_nick: str = "Player 1",
        p2_nick: str = "Player 2",
        challenge: bool = False,
        six_star: bool = False,
        stage_type: str | int | None = None,
        scene_name: str = "",
        external_scene_bundle: str | Path | None = None,
        external_dep_bundles: Sequence[str | Path] | None = None,
        custom_manifest: dict[str, Any] | None = None,
        custom_manifest_path: str | Path | None = None,
        pack_ids: Sequence[str] | None = None,
        rune_packages: Sequence[dict[str, Any]] | None = None,
        level_overrides: dict[str, Any] | None = None,
        character_limit: int | None = None,
        activity_id: str = "act2multi",
        scene_id: str = "local_coop_1",
        server_token: str = "coop_token",
        seed: int = 123456,
        sync_timestamp: int = 1798588800,
        shared_cost: bool = False,
        shared_deploy_limit: bool = False,
        pre_lua: str = "",
        skip_avg: bool = True,
        step_duration_ms: int = 66,
        check_interval_steps: int = 15,
    ) -> CooperateMatchDescriptor:
        """Convenience factory for a standard 2-player Co-op match descriptor."""
        return cls(
            stage=stage,
            custom_level=custom_level,
            custom_map=custom_map,
            challenge=challenge,
            six_star=six_star,
            stage_type=stage_type,
            scene_name=scene_name,
            external_scene_bundle=external_scene_bundle,
            external_dep_bundles=list(external_dep_bundles) if external_dep_bundles else None,
            custom_manifest=copy.deepcopy(custom_manifest) if custom_manifest is not None else None,
            custom_manifest_path=custom_manifest_path,
            pack_ids=list(pack_ids) if pack_ids else None,
            rune_packages=[copy.deepcopy(r) for r in rune_packages] if rune_packages else None,
            level_overrides=copy.deepcopy(level_overrides) if level_overrides else None,
            character_limit=character_limit,
            activity_id=activity_id,
            scene_id=scene_id,
            server_token=server_token,
            seed=int(seed),
            sync_timestamp=int(sync_timestamp),
            shared_cost=bool(shared_cost),
            shared_deploy_limit=bool(shared_deploy_limit),
            players=[
                CooperatePlayerDescriptor(
                    uid=str(p1_uid),
                    nick=str(p1_nick),
                    side=1,
                    operators=[copy.deepcopy(op) for op in p1_operators],
                ),
                CooperatePlayerDescriptor(
                    uid=str(p2_uid),
                    nick=str(p2_nick),
                    side=2,
                    operators=[copy.deepcopy(op) for op in p2_operators],
                ),
            ],
            pre_lua=pre_lua,
            skip_avg=bool(skip_avg),
            step_duration_ms=int(step_duration_ms),
            check_interval_steps=int(check_interval_steps),
        )

    def ordered_players(self) -> tuple[CooperatePlayerDescriptor, CooperatePlayerDescriptor]:
        """Return ``(p1, p2)`` ordered by ``side`` and validate room invariants."""
        if len(self.players) != 2:
            raise ValueError(f"CooperateMatchDescriptor requires exactly 2 players, got {len(self.players)}")
        ordered = sorted(self.players, key=lambda p: int(p.side))
        p1, p2 = ordered[0], ordered[1]
        if p1.uid == p2.uid:
            raise ValueError(f"CooperateMatchDescriptor players must have distinct uids, both are {p1.uid!r}")
        if int(p1.side) == int(p2.side):
            raise ValueError(f"CooperateMatchDescriptor players must have distinct sides, both are {p1.side}")
        return p1, p2

    def player_pair(
        self,
        *,
        player_uid: str | None = None,
        player_side: int | None = None,
    ) -> tuple[CooperatePlayerDescriptor, CooperatePlayerDescriptor]:
        """Resolve ``(self_player, partner_player)`` by ``player_uid`` or ``player_side``."""
        p1, p2 = self.ordered_players()
        if player_uid is not None:
            uid_s = str(player_uid)
            if p1.uid == uid_s:
                return p1, p2
            if p2.uid == uid_s:
                return p2, p1
            raise ValueError(f"Unknown player_uid {uid_s!r}; expected one of {[p1.uid, p2.uid]}")
        if player_side is not None:
            side_i = int(player_side)
            if int(p1.side) == side_i:
                return p1, p2
            if int(p2.side) == side_i:
                return p2, p1
            raise ValueError(f"Unknown player_side {side_i}; expected one of {[p1.side, p2.side]}")
        return p1, p2

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "custom_level": _path_to_jsonable(self.custom_level),
            "custom_map": _path_to_jsonable(self.custom_map),
            "challenge": bool(self.challenge),
            "six_star": bool(self.six_star),
            "stage_type": self.stage_type,
            "scene_name": self.scene_name,
            "external_scene_bundle": str(self.external_scene_bundle) if self.external_scene_bundle else None,
            "external_dep_bundles": (
                [str(p) for p in self.external_dep_bundles] if self.external_dep_bundles else None
            ),
            "custom_manifest": copy.deepcopy(self.custom_manifest) if self.custom_manifest is not None else None,
            "custom_manifest_path": str(self.custom_manifest_path) if self.custom_manifest_path else None,
            "pack_ids": list(self.pack_ids) if self.pack_ids else None,
            "rune_packages": copy.deepcopy(self.rune_packages) if self.rune_packages else None,
            "level_overrides": copy.deepcopy(self.level_overrides) if self.level_overrides else None,
            "character_limit": self.character_limit,
            "activity_id": self.activity_id,
            "scene_id": self.scene_id,
            "server_token": self.server_token,
            "seed": int(self.seed),
            "sync_timestamp": int(self.sync_timestamp),
            "shared_cost": bool(self.shared_cost),
            "shared_deploy_limit": bool(self.shared_deploy_limit),
            "players": [p.to_dict() for p in self.players],
            "pre_lua": self.pre_lua,
            "skip_avg": bool(self.skip_avg),
            "step_duration_ms": int(self.step_duration_ms),
            "check_interval_steps": int(self.check_interval_steps),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CooperateMatchDescriptor:
        return cls(
            stage=str(data.get("stage") or ""),
            custom_level=copy.deepcopy(data.get("custom_level")),
            custom_map=copy.deepcopy(data.get("custom_map")),
            challenge=bool(data.get("challenge", False)),
            six_star=bool(data.get("six_star", False)),
            stage_type=data.get("stage_type"),
            scene_name=str(data.get("scene_name") or ""),
            external_scene_bundle=data.get("external_scene_bundle"),
            external_dep_bundles=(
                list(data["external_dep_bundles"]) if data.get("external_dep_bundles") else None
            ),
            custom_manifest=copy.deepcopy(data.get("custom_manifest")),
            custom_manifest_path=data.get("custom_manifest_path"),
            pack_ids=list(data["pack_ids"]) if data.get("pack_ids") else None,
            rune_packages=copy.deepcopy(data.get("rune_packages")),
            level_overrides=copy.deepcopy(data.get("level_overrides")),
            character_limit=(
                int(data["character_limit"]) if data.get("character_limit") is not None else None
            ),
            activity_id=str(data.get("activity_id") or "act2multi"),
            scene_id=str(data.get("scene_id") or "local_coop_1"),
            server_token=str(data.get("server_token") or "coop_token"),
            seed=int(data.get("seed", 123456)),
            sync_timestamp=int(data.get("sync_timestamp", 1798588800)),
            shared_cost=bool(data.get("shared_cost", False)),
            shared_deploy_limit=bool(data.get("shared_deploy_limit", False)),
            players=[CooperatePlayerDescriptor.from_dict(p) for p in (data.get("players") or ())],
            pre_lua=str(data.get("pre_lua") or ""),
            skip_avg=bool(data.get("skip_avg", True)),
            step_duration_ms=int(data.get("step_duration_ms", 66)),
            check_interval_steps=int(data.get("check_interval_steps", 15)),
        )


# ---------------------------------------------------------------------------
# Layer 2: Pure client-side BattleSpec builder (local OR centralized server)
# ---------------------------------------------------------------------------


def build_cooperate_battle_spec(
    descriptor: CooperateMatchDescriptor,
    *,
    player_uid: str | None = None,
    player_side: int | None = None,
    server_address: str,
    server_token: str | None = None,
    extra_pre_lua: str = "",
) -> BattleSpec:
    """Build a client ``BattleSpec`` for one player from a ``CooperateMatchDescriptor``.

    Works identically whether ``server_address`` points to a local ``CooperateRelayServer``
    or a remote centralized Co-op room server.
    """
    me, partner = descriptor.player_pair(player_uid=player_uid, player_side=player_side)

    level_overrides: dict[str, Any] | None = (
        copy.deepcopy(descriptor.level_overrides) if descriptor.level_overrides else None
    )
    if descriptor.character_limit is not None:
        level_overrides = dict(level_overrides or {})
        opts = dict(level_overrides.get("options") or {})
        opts["character_limit"] = int(descriptor.character_limit)
        level_overrides["options"] = opts

    pre_lua = "\n".join(part for part in (descriptor.pre_lua, extra_pre_lua) if part)

    return BattleSpec(
        stage=descriptor.stage,
        custom_level=descriptor.custom_level,
        custom_map=descriptor.custom_map,
        challenge=descriptor.challenge,
        six_star=descriptor.six_star,
        mode="COOPERATE",
        game_tag="multiplay",
        stage_type=descriptor.stage_type,
        scene_name=descriptor.scene_name,
        external_scene_bundle=descriptor.external_scene_bundle,
        external_dep_bundles=(
            list(descriptor.external_dep_bundles) if descriptor.external_dep_bundles else None
        ),
        operators=copy.deepcopy(me.operators),
        custom_manifest=(
            copy.deepcopy(descriptor.custom_manifest) if descriptor.custom_manifest is not None else None
        ),
        custom_manifest_path=descriptor.custom_manifest_path,
        pack_ids=list(descriptor.pack_ids) if descriptor.pack_ids else None,
        level_overrides=level_overrides,
        rune_packages=copy.deepcopy(descriptor.rune_packages) if descriptor.rune_packages else None,
        cooperate={
            "enabled": True,
            "activity_id": descriptor.activity_id,
            "scene_id": descriptor.scene_id,
            "server_address": str(server_address),
            "server_token": str(server_token if server_token is not None else descriptor.server_token),
            "player_uid": me.uid,
            "partner_uid": partner.uid,
            "player_nick": me.nick,
            "partner_nick": partner.nick,
            "player_avatar_type": str(me.avatar_type or "ICON").strip() or "ICON",
            "player_avatar_id": me.resolved_avatar_id(),
            "partner_avatar_type": str(partner.avatar_type or "ICON").strip() or "ICON",
            "partner_avatar_id": partner.resolved_avatar_id(),
            "player_side": int(me.side),
            "partner_operators": copy.deepcopy(partner.operators),
            "sync_timestamp": int(descriptor.sync_timestamp),
            "shared_cost": bool(descriptor.shared_cost),
            "shared_deploy_limit": bool(descriptor.shared_deploy_limit),
        },
        pre_lua=pre_lua,
        seed=int(descriptor.seed),
        skip_avg=bool(descriptor.skip_avg),
    )


# ---------------------------------------------------------------------------
# Layer 3: Relay config conversion + Local 2-client test harness
# ---------------------------------------------------------------------------


def _resolved_operator_to_card_kwargs(
    op: Mapping[str, Any],
    *,
    inst_id: int,
    char_inst_id: int,
) -> dict[str, Any]:
    """Map a resolved ``OperatorInput`` dict to ``CooperateCardSpec`` constructor kwargs."""
    raw_skill_level = int(op.get("skill_level", 7))
    skill_index = int(op.get("skill_index", 0))
    if skill_index < 0:
        main_skill_lvl = 1
        spec_skill_lvl = 0
    else:
        main_skill_lvl = max(1, min(7, raw_skill_level))
        spec_skill_lvl = max(0, min(3, raw_skill_level - 7))

    favor_phase = int(op.get("favor_battle_phase", 0) or 0)
    favor_point = int(round(favor_phase * 255.7)) if favor_phase > 0 else 0

    mod = op.get("module")
    if isinstance(mod, Mapping) and mod.get("id"):
        equip_id = str(mod["id"])
        equip_level = max(1, min(3, int(mod.get("level", 3))))
    else:
        equip_id = ""
        equip_level = 0

    return {
        "inst_id": int(inst_id),
        "char_inst_id": int(char_inst_id),
        "char_id": str(op.get("base_id") or op["id"]),
        "level": int(op.get("level", 90)),
        "phase": int(op.get("phase", 2)),
        "favor_point": favor_point,
        "potential_rank": int(op.get("potential_rank", 0)),
        "skill_index": skill_index,
        "skill_level": main_skill_lvl,
        "spec_skill_level": spec_skill_lvl,
        "skin_id": str(op.get("skin_id") or ""),
        "equip_id": equip_id,
        "equip_level": equip_level,
        "tmpl_id": str(op.get("template_id") or ""),
    }


def _resolve_descriptor_stage_and_squads(
    descriptor: CooperateMatchDescriptor,
    *,
    state: Path = STATE,
    progress=lambda *a, **k: None,
) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Resolve canonical ``stage_id`` and normalized operator dicts for both players."""
    state = Path(state).resolve()
    p1, p2 = descriptor.ordered_players()

    if descriptor.custom_level is not None:
        if descriptor.stage:
            stage_id = descriptor.stage
        elif isinstance(descriptor.custom_level, (str, Path)):
            stage_id = Path(descriptor.custom_level).stem
        else:
            stage_id = "custom_sandbox"
    else:
        if not descriptor.stage:
            raise ValueError("CooperateMatchDescriptor 必须提供 stage 或 custom_level")
        stages = load_stage_index(state, progress=progress)
        st = resolve_stage_spec(
            stages,
            descriptor.stage,
            challenge=descriptor.challenge,
            six_star=descriptor.six_star,
        )
        stage_id = str(st["stageId"])

    custom_op_defs: dict[str, dict[str, Any]] = {}
    if descriptor.pack_ids or descriptor.custom_manifest_path or descriptor.custom_manifest:
        probe_spec = build_cooperate_battle_spec(
            descriptor,
            player_uid=p1.uid,
            server_address="127.0.0.1:0",
        )
        resolved_spec = resolve_battle_spec_packs(probe_spec, state=state, mode="COOPERATE")
        manifest_path = Path(resolved_spec.custom_manifest_path).resolve() if resolved_spec.custom_manifest_path else None
        custom_op_defs = extract_custom_operator_defs(
            {
                "custom_manifest": resolved_spec.custom_manifest,
                "custom_manifest_path": str(manifest_path) if manifest_path else None,
            },
            manifest_local_path=manifest_path,
        )

    _, common_ops = load_material_catalog(state)
    resolved_squads: dict[str, list[dict[str, Any]]] = {
        p1.uid: [resolve_operator_or_custom(op, common_ops, custom_op_defs) for op in p1.operators],
        p2.uid: [resolve_operator_or_custom(op, common_ops, custom_op_defs) for op in p2.operators],
    }
    return stage_id, resolved_squads


def build_relay_config(
    descriptor: CooperateMatchDescriptor,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    state: Path = STATE,
    progress=lambda *a, **k: None,
) -> CooperateRelayConfig:
    """Build a ``CooperateRelayConfig`` from a ``CooperateMatchDescriptor``."""
    p1, p2 = descriptor.ordered_players()
    stage_id, resolved_squads = _resolve_descriptor_stage_and_squads(
        descriptor,
        state=state,
        progress=progress,
    )

    player_squads: dict[str, list[CooperateCardSpec]] = {}
    for player, id_base in ((p1, 100), (p2, 200)):
        cards: list[CooperateCardSpec] = []
        for idx, op in enumerate(resolved_squads[player.uid], start=1):
            card_id = id_base + idx
            cards.append(
                CooperateCardSpec(
                    **_resolved_operator_to_card_kwargs(
                        op,
                        inst_id=card_id,
                        char_inst_id=card_id,
                    )
                )
            )
        player_squads[player.uid] = cards

    return CooperateRelayConfig(
        stage_id=stage_id,
        seed=int(descriptor.seed),
        scene_id=descriptor.scene_id,
        server_token=descriptor.server_token,
        player_uids=(p1.uid, p2.uid),
        player_squads=player_squads,
        step_duration_ms=int(descriptor.step_duration_ms),
        check_interval_steps=int(descriptor.check_interval_steps),
        metadata={
            "activity_id": descriptor.activity_id,
            "shared_cost": bool(descriptor.shared_cost),
            "shared_deploy_limit": bool(descriptor.shared_deploy_limit),
            "pack_ids": list(descriptor.pack_ids) if descriptor.pack_ids else [],
            "custom_map": bool(descriptor.custom_map),
            "custom_level": bool(descriptor.custom_level),
        },
        host=str(host),
        port=int(port),
    )


def _spawn_isolated_client(
    *,
    spec: BattleSpec,
    slot: str,
    dev_port: int,
    headless: bool,
    offscreen_gpu: bool,
    window_size: tuple[int, int],
    renderer: str,
    lp_threads: int,
    state: Path,
    progress=lambda *a, **k: None,
) -> tuple[BattleSession, PlayerProcessHandle]:
    """Prepare one isolated worker slot and spawn its ``ArkStudioPlayer.exe`` (non-blocking)."""
    state = Path(state).resolve()
    slot_clean = str(slot).strip().replace("/", "_")
    runtime_dir = state / "runtimes" / slot_clean
    wineprefix = state.parent / "wineprefixes" / slot_clean

    config_path, prep_meta, name_to_id, stage_obj = prepare_battle_config(
        spec,
        state=state,
        runtime_dir=runtime_dir,
        slot=slot_clean,
        incremental=False,
        deployed_files=None,
        progress=progress,
    )

    records_dir = state / "records"
    stage_label = (stage_obj.get("code") or stage_obj.get("id") or "sandbox").replace("/", "_").replace("#", "_")
    log_dir = state / "logs" / f"coop-{stage_label}-{slot_clean}-{dev_port}"
    log_dir.mkdir(parents=True, exist_ok=True)
    unity_log = log_dir / "unity-player.log"
    wine_log = log_dir / "wine-stderr.log"

    win_w = int(window_size[0]) & ~1
    win_h = int(window_size[1]) & ~1
    mode_desc = "headless" if headless else ("offscreen-gpu" if offscreen_gpu else "GUI")
    progress(f"Spawning {slot_clean} on 127.0.0.1:{dev_port} ({mode_desc}, {win_w}x{win_h})...")

    handle = spawn_player(
        PlayerLaunchSpec(
            wineprefix=wineprefix,
            runtime_dir=runtime_dir,
            config_path=config_path,
            records_dir=records_dir,
            unity_log=unity_log,
            wine_log=wine_log,
            dev_port=dev_port,
            headless=headless,
            offscreen_gpu=offscreen_gpu,
            window_size=(win_w, win_h),
            renderer=renderer,
            lp_threads=lp_threads,
            pause_on_start=False,  # Cooperate requires live Update() for TCP handshake & lockstep
            display="auto",
            use_xvfb=True,
            use_virtual_desktop=True,
            slot=slot_clean,
            state_dir=state,
            detached=False,
        )
    )

    sess = BattleSession(
        DevChannelClient(port=dev_port),
        name_to_char_id=name_to_id,
        owned_handle=handle,
        display=handle.display,
        headless=headless,
        window_size=(win_w, win_h),
        renderer=renderer,
        lp_threads=lp_threads,
        log_dir=log_dir,
        state_dir=state,
        runtime_dir=runtime_dir,
        slot=slot_clean,
        deployed_files=prep_meta.get("deployed_files") or {},
        meta={
            "port": dev_port,
            "slot": slot_clean,
            "stage": stage_obj,
            "config_path": str(config_path),
            "unity_log": str(unity_log),
            "startup_log": str(handle.startup_log),
            "headless": headless,
            "name_to_char_id": name_to_id,
            **{k: v for k, v in prep_meta.items() if k not in ("deployed_files", "dep_atoms")},
        },
    )
    if prep_meta.get("dep_atoms") is not None:
        sess._deployed_dep_atoms = set(prep_meta["dep_atoms"])
        sess._dep_atoms_ready = True
    return sess, handle


class CooperateLocalSession:
    """Context manager running a local ``CooperateRelayServer`` + 2 isolated ``ArkStudioPlayer`` clients."""

    def __init__(
        self,
        *,
        descriptor: CooperateMatchDescriptor,
        server: CooperateRelayServer,
        server_address: str,
        p1: BattleSession,
        p2: BattleSession,
        spec_p1: BattleSpec,
        spec_p2: BattleSpec,
    ) -> None:
        self.descriptor = descriptor
        self.server = server
        self.server_address = server_address
        self.p1 = p1
        self.p2 = p2
        self.spec_p1 = spec_p1
        self.spec_p2 = spec_p2
        self._closed = False

    @classmethod
    def start(
        cls,
        *,
        descriptor: CooperateMatchDescriptor | None = None,
        stage: str = DEFAULT_COOP_STAGE,
        custom_level: str | Path | dict[str, Any] | None = None,
        custom_map: str | Path | dict[str, Any] | None = None,
        p1_operators: Sequence[str | dict[str, Any]] = DEFAULT_P1_OPERATORS,
        p2_operators: Sequence[str | dict[str, Any]] = DEFAULT_P2_OPERATORS,
        p1_uid: str = "100001",
        p2_uid: str = "100002",
        p1_nick: str = "Player 1",
        p2_nick: str = "Player 2",
        pack_ids: Sequence[str] | None = None,
        shared_cost: bool = False,
        shared_deploy_limit: bool = False,
        character_limit: int | None = None,
        seed: int = 123456,
        slot_p1: str = "coop_p1",
        slot_p2: str = "coop_p2",
        dev_port_p1: int | None = None,
        dev_port_p2: int | None = None,
        relay_host: str = "127.0.0.1",
        relay_port: int = 0,
        headless: bool = True,
        offscreen_gpu: bool = False,
        window_size: tuple[int, int] | None = None,
        renderer: str = "vulkan",
        lp_threads: int | None = None,
        ensure_lab: bool = True,
        trace: bool = True,
        wait_ready: bool = True,
        timeout: float = 180.0,
        state: Path = STATE,
        progress=lambda *a, **k: None,
    ) -> CooperateLocalSession:
        s1 = str(slot_p1 or "").strip()
        s2 = str(slot_p2 or "").strip()
        if not s1 or not s2:
            raise ValueError("slot_p1 and slot_p2 must both be non-empty isolated worker slot names")
        if s1 == s2:
            raise ValueError(f"P1 and P2 MUST use distinct worker slots (both got {s1!r})")

        eff_desc = (
            descriptor
            if descriptor is not None
            else CooperateMatchDescriptor.create(
                stage=stage,
                custom_level=custom_level,
                custom_map=custom_map,
                p1_operators=p1_operators,
                p2_operators=p2_operators,
                p1_uid=p1_uid,
                p2_uid=p2_uid,
                p1_nick=p1_nick,
                p2_nick=p2_nick,
                pack_ids=pack_ids,
                shared_cost=shared_cost,
                shared_deploy_limit=shared_deploy_limit,
                character_limit=character_limit,
                seed=seed,
            )
        )
        p1_desc, p2_desc = eff_desc.ordered_players()

        relay_cfg = build_relay_config(
            eff_desc,
            host=relay_host,
            port=int(relay_port),
            state=state,
            progress=progress,
        )
        server = CooperateRelayServer(relay_cfg)
        server_address = str(server.start())
        progress(f"CooperateRelayServer listening on {server_address} (stage={relay_cfg.stage_id})")

        eff_window_size = window_size if window_size is not None else ((1280, 720) if headless else (960, 540))
        eff_lp_threads = int(lp_threads) if lp_threads is not None else _default_lp_threads(headless)

        port1 = int(dev_port_p1) if dev_port_p1 else pick_free_port()
        port2 = int(dev_port_p2) if dev_port_p2 else pick_free_port()
        while port2 == port1:
            port2 = pick_free_port()

        spec_p1 = build_cooperate_battle_spec(
            eff_desc,
            player_uid=p1_desc.uid,
            server_address=server_address,
        )
        spec_p2 = build_cooperate_battle_spec(
            eff_desc,
            player_uid=p2_desc.uid,
            server_address=server_address,
        )

        sess_p1: BattleSession | None = None
        sess_p2: BattleSession | None = None
        try:
            # Prepare & spawn P1 and P2 sequentially (preparing P1 populates the shared
            # master AB cache first so P2 syncs cleanly without lock contention; neither
            # spawn blocks on battle handshake).
            sess_p1, handle_p1 = _spawn_isolated_client(
                spec=spec_p1,
                slot=s1,
                dev_port=port1,
                headless=headless,
                offscreen_gpu=offscreen_gpu,
                window_size=eff_window_size,
                renderer=renderer,
                lp_threads=eff_lp_threads,
                state=state,
                progress=progress,
            )
            sess_p2, handle_p2 = _spawn_isolated_client(
                spec=spec_p2,
                slot=s2,
                dev_port=port2,
                headless=headless,
                offscreen_gpu=offscreen_gpu,
                window_size=eff_window_size,
                renderer=renderer,
                lp_threads=eff_lp_threads,
                state=state,
                progress=progress,
            )

            if wait_ready:
                def _wait_one(
                    label: str,
                    sess: BattleSession,
                    handle: PlayerProcessHandle,
                    spec: BattleSpec,
                ) -> None:
                    sess._wait_until_ready(
                        startup_log=handle.startup_log,
                        handle=handle,
                        pause_on_start=False,
                        timeout=timeout,
                    )
                    if ensure_lab:
                        sess.ensure_lab_runtime()
                        if spec.skip_avg:
                            sess.skip_avg(True)
                    if trace:
                        sess.trace_config(enabled=True)
                    progress(f"{label} battle ready (port={sess.meta.get('port')})")

                # Wait concurrently so P1 and P2 complete relay handshake together!
                with ThreadPoolExecutor(max_workers=2) as pool:
                    f1 = pool.submit(_wait_one, s1, sess_p1, handle_p1, spec_p1)
                    f2 = pool.submit(_wait_one, s2, sess_p2, handle_p2, spec_p2)
                    f1.result()
                    f2.result()

            return cls(
                descriptor=eff_desc,
                server=server,
                server_address=server_address,
                p1=sess_p1,
                p2=sess_p2,
                spec_p1=spec_p1,
                spec_p2=spec_p2,
            )
        except Exception:
            if sess_p1 is not None:
                try:
                    sess_p1.close()
                except Exception:
                    pass
            if sess_p2 is not None:
                try:
                    sess_p2.close()
                except Exception:
                    pass
            try:
                server.stop()
            except Exception:
                pass
            raise

    def status(self) -> dict[str, Any]:
        """Return live relay server status combined with both player process states."""
        srv_status = self.server.get_status() if hasattr(self.server, "get_status") else {}
        return {
            "server_address": self.server_address,
            "server": srv_status,
            "p1": {
                "slot": self.p1.meta.get("slot"),
                "port": self.p1.meta.get("port"),
                "alive": self.p1.process_handle is not None and self.p1.process_handle.poll() is None,
            },
            "p2": {
                "slot": self.p2.meta.get("slot"),
                "port": self.p2.meta.get("port"),
                "alive": self.p2.process_handle is not None and self.p2.process_handle.poll() is None,
            },
        }

    def wait_for_exit(self, *, duration: float | None = None, poll_interval: float = 0.25) -> None:
        """Keep the local session alive until ``duration`` elapses or either player exits."""
        deadline = (time.monotonic() + float(duration)) if duration is not None else None
        while True:
            if deadline is not None and time.monotonic() >= deadline:
                return
            h1 = self.p1.process_handle
            h2 = self.p2.process_handle
            if (h1 is not None and h1.poll() is not None) or (h2 is not None and h2.poll() is not None):
                return
            time.sleep(poll_interval)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.p1.close()
        finally:
            try:
                self.p2.close()
            finally:
                self.server.stop()

    def __enter__(self) -> CooperateLocalSession:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


# ---------------------------------------------------------------------------
# CLI entrypoint (`python -m arkbattle.cooperate.launcher`)
# ---------------------------------------------------------------------------


def _parse_ops_csv(raw: str) -> list[str]:
    return [tok.strip() for tok in str(raw or "").split(",") if tok.strip()]


def _parse_window_size(raw: str | None) -> tuple[int, int] | None:
    if not raw:
        return None
    parts = raw.lower().split("x", 1)
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"Invalid --window-size {raw!r}; expected WxH (e.g. 960x540)")
    return (int(parts[0]), int(parts[1]))


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m arkbattle.cooperate.launcher",
        description="Launch a local 2-player Arknights CooperateGameMode session on any stage or custom map.",
    )
    parser.add_argument("--stage", default=DEFAULT_COOP_STAGE, help="Official stage code/ID (default: HS-8)")
    parser.add_argument("--custom-level", default=None, help="Optional custom LevelData JSON path")
    parser.add_argument("--custom-map", default=None, help="Optional custom EditorProject/map_config JSON path")
    parser.add_argument("--pack", action="append", default=[], help="Optional ark-pack-v1 pack ID or path (repeatable)")
    parser.add_argument(
        "--p1-ops",
        default=",".join(DEFAULT_P1_OPERATORS),
        help="Comma-separated P1 operators (Chinese names or char_* IDs)",
    )
    parser.add_argument(
        "--p2-ops",
        default=",".join(DEFAULT_P2_OPERATORS),
        help="Comma-separated P2 operators (Chinese names or char_* IDs)",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--headless", action="store_true", help="Run both players headless (default)")
    mode_group.add_argument("--gui", action="store_true", help="Run both players with visible GUI windows")
    parser.add_argument("--shared-cost", action="store_true", help="Enable shared DP pool across both players")
    parser.add_argument("--shared-deploy-limit", action="store_true", help="Enable shared deployment limit")
    parser.add_argument("--character-limit", type=int, default=None, help="Override level character_limit")
    parser.add_argument("--seed", type=int, default=123456, help="Deterministic battle RNG seed")
    parser.add_argument("--slot-p1", default="coop_p1", help="Isolated worker slot name for P1")
    parser.add_argument("--slot-p2", default="coop_p2", help="Isolated worker slot name for P2")
    parser.add_argument("--dev-port-p1", type=int, default=0, help="Explicit DevChannel TCP port for P1 (0=auto)")
    parser.add_argument("--dev-port-p2", type=int, default=0, help="Explicit DevChannel TCP port for P2 (0=auto)")
    parser.add_argument("--window-size", default=None, help="Window size WxH (GUI default: 960x540)")
    parser.add_argument("--timeout", type=float, default=180.0, help="Startup readiness timeout in seconds")
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Optional run duration in seconds before clean shutdown (default: wait until exit or Ctrl+C)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan & materialize P1/P2 battle configs without spawning ArkStudioPlayer.exe",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    headless = not bool(args.gui)
    descriptor = CooperateMatchDescriptor.create(
        stage="" if (args.custom_level and args.stage == DEFAULT_COOP_STAGE) else args.stage,
        custom_level=args.custom_level,
        custom_map=args.custom_map,
        p1_operators=_parse_ops_csv(args.p1_ops),
        p2_operators=_parse_ops_csv(args.p2_ops),
        pack_ids=list(args.pack) if args.pack else None,
        shared_cost=bool(args.shared_cost),
        shared_deploy_limit=bool(args.shared_deploy_limit),
        character_limit=args.character_limit,
        seed=int(args.seed),
    )

    def _log(*a: Any, **k: Any) -> None:
        if k:
            print("[coop]", *a, k, flush=True)
        else:
            print("[coop]", *a, flush=True)

    if args.dry_run:
        p1_desc, p2_desc = descriptor.ordered_players()
        spec_p1 = build_cooperate_battle_spec(descriptor, player_uid=p1_desc.uid, server_address="127.0.0.1:19200")
        spec_p2 = build_cooperate_battle_spec(descriptor, player_uid=p2_desc.uid, server_address="127.0.0.1:19200")
        cfg_p1, meta_p1, _, stage_obj = prepare_battle_config(spec_p1, progress=_log)
        cfg_p2, meta_p2, _, _ = prepare_battle_config(
            spec_p2,
            incremental=True,
            deployed_files=meta_p1.get("deployed_files"),
            satisfied_dep_atoms=meta_p1.get("dep_atoms"),
            progress=_log,
        )
        print(
            json.dumps(
                {
                    "stage": stage_obj,
                    "p1_config": str(cfg_p1),
                    "p2_config": str(cfg_p2),
                    "p1_packages": meta_p1.get("packages"),
                    "p2_fast_cache_hit": meta_p2.get("fast_cache_hit"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    try:
        with CooperateLocalSession.start(
            descriptor=descriptor,
            slot_p1=args.slot_p1,
            slot_p2=args.slot_p2,
            dev_port_p1=args.dev_port_p1 or None,
            dev_port_p2=args.dev_port_p2 or None,
            headless=headless,
            window_size=_parse_window_size(args.window_size),
            timeout=float(args.timeout),
            progress=_log,
        ) as sess:
            _log(f"Both clients ready! Status: {json.dumps(sess.status(), ensure_ascii=False)}")
            sess.wait_for_exit(duration=args.duration)
    except KeyboardInterrupt:
        _log("Interrupted by user; shutting down cleanly.")
    return 0


__all__ = [
    "DEFAULT_COOP_STAGE",
    "DEFAULT_P1_OPERATORS",
    "DEFAULT_P2_OPERATORS",
    "CooperateLocalSession",
    "CooperateMatchDescriptor",
    "CooperatePlayerDescriptor",
    "build_cooperate_battle_spec",
    "build_relay_config",
    "main",
]


if __name__ == "__main__":
    sys.exit(main())
