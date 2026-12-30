"""Full socket-level & controller E2E tests for AutoChess TCP Server (`server.py`)."""

from __future__ import annotations

import asyncio
import unittest

from arkbattle.autochess.catalog import AutoChessCatalog
from arkbattle.autochess.codec import (
    ActionUp,
    AllStateSyncDn,
    AutoChessBattleChessPosUnitInfo,
    AutoChessBattlePreparationReadyType,
    AutoChessBattleRoundEnemyInfo,
    AutoChessBattleStepActionData,
    AutoChessBattleStepActionOperate,
    AutoChessGameStateType,
    AutoChessItemType,
    AutoChessSelfBattleBondAddInfo,
    AutoChessSelfBattleKillRecord,
    BattleQuitUp,
    ChangePositionDn,
    ChangePositionUp,
    ChangeStatusDn,
    ChatDn,
    ChatReqUp,
    CommonJoinDn,
    CommonJoinUp,
    CommonProtocolRetCode,
    Direction,
    FrameBuffer,
    HeartBeatDn,
    HeartBeatUp,
    HistoryDn,
    HistoryUp,
    LoadingReadyUp,
    MsgId,
    PauseUp,
    PlayerKickDn,
    PreparationReadyUp,
    PreparationStatusDn,
    PreparationStatusResp,
    PreparationStatusRespRetCode,
    QuickViewDn,
    QuickViewUp,
    ResumeUp,
    SelfBattleAddBondUp,
    SelfBattleFinishUp,
    SelfBattleKillEnemyUp,
    ShopBuyChessUp,
    ShopFrozeDn,
    ShopFrozeUp,
    ShopRefreshUp,
    SpPreparationPickDn,
    SpPreparationPickUp,
    StepDn,
    decode_packet,
    encode_packet,
)
from arkbattle.autochess.effects import EffectRuleOverride
from arkbattle.autochess.server import (
    AutoChessMatchController,
    AutoChessServerConfig,
    AutoChessServerThread,
    AutoChessTcpServer,
    decode_pos,
    encode_board_pos,
    encode_deck_pos,
)
from arkbattle.autochess.state import GameState, ItemType, PositionType


class TestPosCodeEncoding(unittest.TestCase):
    def test_board_and_deck_pos_roundtrip(self) -> None:
        # Deck slots: 0 -> 0, 1 -> -1, 5 -> -5
        for slot in (0, 1, 2, 9):
            pc = encode_deck_pos(slot)
            self.assertLessEqual(pc, 0)
            pt, gp, sidx = decode_pos(pc)
            self.assertEqual(pt, PositionType.DECK)
            self.assertIsNone(gp)
            self.assertEqual(sidx, slot)

        # Equip deck
        pt, gp, sidx = decode_pos(encode_deck_pos(3), is_equip=True)
        self.assertEqual(pt, PositionType.EQUIP_DECK)
        self.assertEqual(sidx, 3)

        # Board positions: (row << 16) | col
        for row, col in ((1, 0), (3, 7), (5, 11), (0, 4)):
            pc = encode_board_pos(row, col)
            self.assertGreater(pc, 0)
            pt, gp, sidx = decode_pos(pc)
            self.assertEqual(pt, PositionType.BOARD)
            self.assertEqual(gp, (row, col))
            self.assertEqual(sidx, -1)


class _AsyncTestClient:
    """Minimal raw-TCP wire client speaking the exact 2.8.01 binary AutoChess protocol."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.fbuf = FrameBuffer()
        self._pending: list[tuple[int, object, int | None]] = []

    @classmethod
    async def connect(cls, host: str, port: int) -> _AsyncTestClient:
        r, w = await asyncio.open_connection(host, port)
        return cls(r, w)

    async def send(self, msg_id: MsgId, msg: object, req_id: int | None = None) -> None:
        self.writer.write(encode_packet(msg_id, msg, req_id=req_id))
        await self.writer.drain()

    async def recv_one(self, timeout: float = 3.0) -> tuple[int, object, int | None]:
        while not self._pending:
            chunk = await asyncio.wait_for(self.reader.read(65536), timeout=timeout)
            if not chunk:
                raise EOFError("Server closed connection")
            self.fbuf.feed(chunk)
            for mid, payload in self.fbuf.pop_frames():
                msg, req_id = decode_packet(mid, payload, strict=True)
                self._pending.append((mid, msg, req_id))
        return self._pending.pop(0)

    async def recv_until(self, target_msg_id: MsgId, timeout: float = 3.0) -> tuple[object, int | None, list[tuple[int, object, int | None]]]:
        seen: list[tuple[int, object, int | None]] = []
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            rem = deadline - asyncio.get_running_loop().time()
            if rem <= 0:
                raise TimeoutError(f"Timed out waiting for {target_msg_id}; saw {[m for m, _, _ in seen]}")
            mid, msg, req_id = await self.recv_one(timeout=rem)
            seen.append((mid, msg, req_id))
            if mid == int(target_msg_id):
                return msg, req_id, seen

    async def close(self) -> None:
        self.writer.close()
        await self.writer.wait_closed()


class TestAutoChessTcpServerE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = AutoChessCatalog.load()

    def test_full_solo_tcp_lifecycle_from_join_to_boss_settle(self) -> None:
        """Full real-TCP roundtrip: Join -> Sync -> LoadingReady -> SP_PREPARE -> Shop/Equip/Deploy/Skill -> Battle -> 20Hz Boss -> Settle."""

        async def _run() -> None:
            cfg = AutoChessServerConfig(
                mode_id="mode_single_funny",
                stage_id="act3autochess_m01",
                band_id="band_amiya",
                seed=777,
                player_uid="uid_test_solo",
                boss_tick_interval_sec=0.015,
            )
            ctrl = AutoChessMatchController(self.catalog, cfg)
            srv = AutoChessTcpServer(ctrl, host="127.0.0.1", port=0)
            port = await srv.start()
            client = await _AsyncTestClient.connect("127.0.0.1", port)
            try:
                # 1. HeartBeat
                await client.send(MsgId.HEART_BEAT, HeartBeatUp(seq=1, time=123456789))
                hb_msg, _, _ = await client.recv_until(MsgId.HEART_BEAT_RET)
                self.assertIsInstance(hb_msg, HeartBeatDn)
                self.assertEqual(hb_msg.seq, 1)
                self.assertEqual(hb_msg.time, 123456789)

                # 2. CommonJoinUp -> CommonJoinDn + AllStateSyncDn
                await client.send(
                    MsgId.COMMON_JOIN_UP,
                    CommonJoinUp(uid="uid_test_solo", svr_id="local_ac_scene_1", svr_token="local_token"),
                )
                join_dn, _, _ = await client.recv_until(MsgId.COMMON_JOIN_DN)
                self.assertIsInstance(join_dn, CommonJoinDn)
                self.assertEqual(join_dn.ret_code, CommonProtocolRetCode.OK)

                sync_dn, _, _ = await client.recv_until(MsgId.ALL_STATE_SYNC_DN)
                self.assertIsInstance(sync_dn, AllStateSyncDn)
                data = sync_dn.all_state_sync_data
                self.assertEqual(data.mode_id, "mode_single_funny")
                self.assertEqual(data.stage_id, "act3autochess_m01")
                self.assertEqual(len(data.static_players), 1)
                self.assertGreater(len(data.static_players[0].squad), 100)
                self.assertGreaterEqual(len(data.enemy_types), 1)

                # 3. LoadingReadyUp with synthetic waves for R1..R9
                round_enemies = [
                    AutoChessBattleRoundEnemyInfo(
                        enemy_type=0,
                        enemy_key="enemy_1007_slime_2",
                        action_index=0,
                        count=3,
                        round=r,
                    )
                    for r in range(1, 10)
                ]
                await client.send(MsgId.LOADING_READY_UP, LoadingReadyUp(round_enemies=round_enemies))
                st_dn, _, _ = await client.recv_until(MsgId.CHANGE_STATUS_DN)
                self.assertIsInstance(st_dn, ChangeStatusDn)
                scene = st_dn.scene_status
                self.assertEqual(scene.round, 1)
                self.assertIn(scene.state, (AutoChessGameStateType.SP_PREPARE, AutoChessGameStateType.PREPARE))

                # Handle SP_PREPARE if R1 is special prepare
                if scene.state == AutoChessGameStateType.SP_PREPARE:
                    self.assertIsNotNone(scene.special_preparation)
                    slot_id = scene.special_preparation.options[0].slot_id
                    await client.send(MsgId.SP_PREPARATION_PICK_UP, SpPreparationPickUp(slot_id=slot_id))
                    sp_dn, _, _ = await client.recv_until(MsgId.SP_PREPARATION_PICK_DN)
                    self.assertIsInstance(sp_dn, SpPreparationPickDn)
                    prep_change, _, _ = await client.recv_until(MsgId.CHANGE_STATUS_DN)
                    self.assertEqual(prep_change.scene_status.state, AutoChessGameStateType.PREPARE)
                    scene = prep_change.scene_status

                # 4. Shop freeze, refresh, buy (RRP 317 -> 354), deploy (327 -> 328), upgrade (321), sell (325)
                await client.send(MsgId.SHOP_FROZE_UP, ShopFrozeUp(is_frozen=True))
                frz_dn, _, _ = await client.recv_until(MsgId.SHOP_FROZE_DN)
                self.assertTrue(frz_dn.is_frozen)
                await client.recv_until(MsgId.PREPARATION_STATUS_DN)

                # Refresh shop
                await client.send(MsgId.SHOP_REFRESH_UP, ShopRefreshUp())
                prep_dn, _, _ = await client.recv_until(MsgId.PREPARATION_STATUS_DN)
                goods = prep_dn.preparation_status.store.goods
                self.assertGreater(len(goods), 0)

                # Buy first affordable char slot via RRP (req_id=42)
                char_slot = next(s for s in ctrl.match.players[0].shop_slots if s.item_type == ItemType.CHAR and not s.sold)
                await client.send(MsgId.SHOP_BUY_CHESS_UP, ShopBuyChessUp(slot_id=char_slot.slot_id, is_special=False), req_id=42)
                buy_resp, resp_req_id, _ = await client.recv_until(MsgId.PREPARATION_STATUS_RESP)
                self.assertIsInstance(buy_resp, PreparationStatusResp)
                self.assertEqual(resp_req_id, 42)
                self.assertEqual(buy_resp.code, PreparationStatusRespRetCode.SUC)
                self.assertIsNotNone(buy_resp.preparation_status)
                self.assertGreaterEqual(len(buy_resp.preparation_status.char_chess), 1)
                bought_inst_id = buy_resp.preparation_status.char_chess[0].inst_id

                # Move bought char to board (row=3, col=5, dir=RIGHT)
                await client.send(
                    MsgId.CHANGE_POSITION_UP,
                    ChangePositionUp(
                        deploy_count=1,
                        unit_position_info=[
                            AutoChessBattleChessPosUnitInfo(
                                inst_id=bought_inst_id,
                                position=encode_board_pos(3, 5),
                                direction=Direction.RIGHT,
                                chess_type=AutoChessItemType.CHAR,
                            )
                        ],
                    ),
                )
                pos_dn, _, _ = await client.recv_until(MsgId.CHANGE_POSITION_DN)
                self.assertIsInstance(pos_dn, ChangePositionDn)
                self.assertEqual(ctrl.match.players[0].chesses[bought_inst_id].grid_pos, (3, 5))
                await client.recv_until(MsgId.PREPARATION_STATUS_DN)

                # QuickView + Chat + Pause/Resume
                await client.send(MsgId.QUICK_VIEW_UP, QuickViewUp())
                qv_dn, _, _ = await client.recv_until(MsgId.QUICK_VIEW_DN)
                self.assertIsInstance(qv_dn, QuickViewDn)
                self.assertEqual(len(qv_dn.view_contents), 1)

                await client.send(MsgId.CHAT_REQ, ChatReqUp(emoji_group="g1", emoji_id="e1"))
                chat_dn, _, _ = await client.recv_until(MsgId.CHAT_DN)
                self.assertEqual(chat_dn.body.emoji_id, "e1")

                await client.send(MsgId.PAUSE_UP, PauseUp())
                p_dn, _, _ = await client.recv_until(MsgId.CHANGE_STATUS_DN)
                self.assertEqual(p_dn.scene_status.state, AutoChessGameStateType.PAUSE)
                await client.send(MsgId.RESUME_UP, ResumeUp())
                r_dn, _, _ = await client.recv_until(MsgId.CHANGE_STATUS_DN)
                self.assertEqual(r_dn.scene_status.state, AutoChessGameStateType.PREPARE)

                # 5. Play through R1..R8 combat and R9 20Hz Boss to SETTLE!
                for r in range(1, 10):
                    if ctrl.match.state == GameState.SP_PREPARE:
                        sp_slot = ctrl.match.sp_prepare_offer.options[0].slot_id
                        await client.send(MsgId.SP_PREPARATION_PICK_UP, SpPreparationPickUp(slot_id=sp_slot))
                        await client.recv_until(MsgId.CHANGE_STATUS_DN)

                    self.assertEqual(ctrl.match.state, GameState.PREPARE, f"Expected PREPARE at R{r}")
                    await client.send(
                        MsgId.PREPARATION_READY_UP,
                        PreparationReadyUp(ready_type=AutoChessBattlePreparationReadyType.READY),
                    )
                    battle_change, _, _ = await client.recv_until(MsgId.CHANGE_STATUS_DN)

                    if r < 9:
                        self.assertEqual(battle_change.scene_status.state, AutoChessGameStateType.BATTLE)
                        self.assertGreater(len(battle_change.scene_status.self_battle_infos), 0)
                        plan = ctrl.match.round_waves[r]
                        e_inst = plan.enemies[0].inst_ids[0]
                        # Send kill + bond add + finish
                        await client.send(
                            MsgId.SELF_BATTLE_KILL_ENEMY_UP,
                            SelfBattleKillEnemyUp(record=AutoChessSelfBattleKillRecord(enemy_inst_id=e_inst)),
                        )
                        await client.send(
                            MsgId.SELF_BATTLE_ADD_BOND_UP,
                            SelfBattleAddBondUp(
                                source_inst_id=bought_inst_id,
                                req_seq=r,
                                bond_add_infos=[AutoChessSelfBattleBondAddInfo(is_temp=False, bond_identifier=1, add_count=2, total_count=2)],
                            ),
                        )
                        await client.send(MsgId.SELF_BATTLE_FINISH_UP, SelfBattleFinishUp(round=r))
                        next_round_dn, _, _ = await client.recv_until(MsgId.CHANGE_STATUS_DN)
                        self.assertEqual(next_round_dn.scene_status.round, r + 1)
                    else:
                        # R9 Boss battle!
                        self.assertEqual(battle_change.scene_status.state, AutoChessGameStateType.BOSS_BATTLE)
                        self.assertIsNotNone(battle_change.scene_status.boss_battle_info)
                        boss_hp = battle_change.scene_status.boss_battle_info.boss_hp
                        self.assertGreater(boss_hp, 0)

                        # Deal lethal damage via ActionUp [341] -> server confirms via StepDn [348] + SETTLE [302]
                        await client.send(
                            MsgId.ACTION_UP,
                            ActionUp(
                                seq=1,
                                uid_index=1,
                                actions=[
                                    AutoChessBattleStepActionData(
                                        operate=AutoChessBattleStepActionOperate.COST_BOSS_HP,
                                        param_list=[boss_hp],
                                    )
                                ],
                            ),
                        )
                        settle_dn, _, seen = await client.recv_until(MsgId.CHANGE_STATUS_DN, timeout=5.0)
                        step_msgs = [m for mid, m, _ in seen if mid == int(MsgId.STEP_DN)]
                        self.assertGreaterEqual(len(step_msgs), 1)
                        # Verify HistoryUp/Dn replay works
                        await client.send(MsgId.HISTORY_UP, HistoryUp(seq=0))
                        hist_dn, _, _ = await client.recv_until(MsgId.HISTORY_DN)
                        self.assertIsInstance(hist_dn, HistoryDn)
                        self.assertGreaterEqual(len(hist_dn.steps), 1)

                        self.assertEqual(settle_dn.scene_status.state, AutoChessGameStateType.SETTLE)
                        self.assertIsNotNone(settle_dn.scene_status.settle_battle_result)
                        self.assertEqual(len(settle_dn.scene_status.settle_battle_result.boss_records), 1)
                        self.assertTrue(settle_dn.scene_status.settle_battle_result.boss_records[0].is_dead)

                # 6. Quit -> PlayerKickDn
                await client.send(MsgId.QUIT_UP, BattleQuitUp())
                kick_dn, _, _ = await client.recv_until(MsgId.PLAYER_KICK_DN)
                self.assertIsInstance(kick_dn, PlayerKickDn)
            finally:
                await client.close()
                await srv.stop()

        asyncio.run(_run())

    def test_server_thread_and_rule_override_integration(self) -> None:
        ov = EffectRuleOverride(
            name="double_yan_layers",
            bond_layer_multipliers={"yanShip": 2.0},
            injected_global_buffs=["aceffect_band_22"],
        )
        cfg = AutoChessServerConfig(
            mode_id="mode_single_1",
            stage_id="act3autochess_m01",
            band_id="band_sarkazb",
            rule_overrides=[ov],
        )
        with AutoChessServerThread(self.catalog, cfg) as srv:
            self.assertTrue(srv.running)
            self.assertGreater(srv.port, 0)
            self.assertEqual(srv.controller.match.players[0].hp, 40)
            self.assertIn("aceffect_band_22", srv.controller.match.players[0].active_effects)
        self.assertFalse(srv.running)


if __name__ == "__main__":
    unittest.main()
