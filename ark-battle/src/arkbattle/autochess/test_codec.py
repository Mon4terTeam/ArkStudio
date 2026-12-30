"""Comprehensive roundtrip and byte-exact golden-vector tests for AutoChess codec."""

from __future__ import annotations

import struct
import unittest

from arkbattle.autochess import (
    HEAD_SIZE,
    MSG_ID_TO_CLASS,
    RRP_MSG_IDS,
    ActionUp,
    AllStateSyncDn,
    AutoAutoChessBattleSpPreparationUpdateInfo,
    AutoChessBattleAllStateSyncData,
    AutoChessBattleBoardStatus,
    AutoChessBattleBossBattleGroupInfo,
    AutoChessBattleBossBattleInfo,
    AutoChessBattleBossEnemyUnitInfo,
    AutoChessBattleBossRoundInfo,
    AutoChessBattleCharBattleStatus,
    AutoChessBattleCharChess,
    AutoChessBattleChessBondInfo,
    AutoChessBattleChessCountInfo,
    AutoChessBattleChessPosUnitInfo,
    AutoChessBattleDamageSrcType,
    AutoChessBattleEffectEnemyInfo,
    AutoChessBattleEquipOrTrapChess,
    AutoChessBattleEscapedEnemyInfo,
    AutoChessBattleHelpBattleInfo,
    AutoChessBattleHelpBattlePlayerInfo,
    AutoChessBattleInfoCheckMeta,
    AutoChessBattlePlayerCardInfo,
    AutoChessBattlePlayerDeploymentInfo,
    AutoChessBattlePlayerLastBattleResult,
    AutoChessBattlePlayerRuntimeInfo,
    AutoChessBattlePlayerStaticInfo,
    AutoChessBattlePreparationReadyType,
    AutoChessBattlePreparationRoundAnalytics,
    AutoChessBattlePreparationStatus,
    AutoChessBattleQuickViewContent,
    AutoChessBattleRoundEnemyInfo,
    AutoChessBattleSceneEndReasonType,
    AutoChessBattleSceneStatus,
    AutoChessBattleSelfBattleInfo,
    AutoChessBattleSelfChoiceInfo,
    AutoChessBattleSettleBossSettleRecordInfo,
    AutoChessBattleSettleInfo,
    AutoChessBattleShopGoodsType,
    AutoChessBattleSpecialEffect,
    AutoChessBattleSpPreparationInfo,
    AutoChessBattleSpPreparePlayer,
    AutoChessBattleSpPrepareSlot,
    AutoChessBattleSquadSlot,
    AutoChessBattleStepActionData,
    AutoChessBattleStepActionOperate,
    AutoChessBattleStepData,
    AutoChessBattleStoreGoodInfo,
    AutoChessBattleStoreInfo,
    AutoChessBroadcast,
    AutoChessChatData,
    AutoChessEffectProgressStatus,
    AutoChessEffectStatus,
    AutoChessGameStateType,
    AutoChessHelpBattleKillInfo,
    AutoChessItemType,
    AutoChessPlayerConnectStateType,
    AutoChessPlayerGameStateType,
    AutoChessPlayerSkillStatus,
    AutoChessSelfBattleBondAddInfo,
    AutoChessSelfBattleEnemyInfo,
    AutoChessSelfBattleKillRecord,
    AutoChessSettleStateType,
    BannedUnit,
    BattleQuitUp,
    BossPlayerGroup,
    BroadcastDn,
    BroadcastUp,
    ByteArrayReader,
    ByteArrayWriter,
    CancelObserveUp,
    ChangePositionDn,
    ChangePositionUp,
    ChangeStatusDn,
    ChatDn,
    ChatReqUp,
    CodecError,
    CommonJoinDn,
    CommonJoinUp,
    CommonProtocolRetCode,
    DeadAutoObDn,
    DeadAutoObUp,
    DestroyChessUp,
    Direction,
    FrameBuffer,
    HeartBeatDn,
    HeartBeatUp,
    HelpBattleEnemyEscapeUp,
    HelpBattleFinishUp,
    HelpBattleKillEnemyUp,
    HistoryDn,
    HistoryUp,
    LoadingReadyUp,
    MsgId,
    ObserveUp,
    PauseUp,
    PlayerKickDn,
    PlayerSkillTargetType,
    PlayerStatusDn,
    PreparationReadyUp,
    PreparationStatusDn,
    PreparationStatusResp,
    PreparationStatusRespRetCode,
    QuickViewDn,
    QuickViewUp,
    ResumeUp,
    SelfBattleAddBondUp,
    SelfBattleEnemyEscapeUp,
    SelfBattleFinishUp,
    SelfBattleInfoUp,
    SelfBattleKillEnemyUp,
    SelfChoicePickUp,
    SettleLikeDn,
    SettleLikeUp,
    ShopBuyChessUp,
    ShopFrozeDn,
    ShopFrozeUp,
    ShopRefreshUp,
    ShopUpgradeUp,
    SpPreparationPickDn,
    SpPreparationPickUp,
    StepDn,
    UseEquipUp,
    UseMagicUp,
    UsePlayerSkillUp,
    decode_frame,
    decode_packet,
    encode_frame,
    encode_packet,
    encode_payload,
    try_decode_frame,
)


def _sample_prep_status(*, with_self_choice: bool = True) -> AutoChessBattlePreparationStatus:
    return AutoChessBattlePreparationStatus(
        uid_index=0,
        hp=30,
        round=3,
        store=AutoChessBattleStoreInfo(
            level=2,
            coin=12,
            upgrade_price=6,
            refresh_price=2,
            is_special_goods=AutoChessBattleShopGoodsType.NORMAL,
            free_refresh_cnt=1,
            special_refresh=False,
            goods=[
                AutoChessBattleStoreGoodInfo(slot_id=0, price=3, chess_identifier=101, is_frozen=False),
                AutoChessBattleStoreGoodInfo(slot_id=1, price=4, chess_identifier=205, is_frozen=True),
            ],
            refresh_seq=4,
        ),
        char_chess=[
            AutoChessBattleCharChess(
                inst_id=10001,
                equip_inst_ids=[20001, 20002],
                chess_identifier=101,
                bond_max_add=2,
                sold_price=3,
            )
        ],
        equip_chess=[AutoChessBattleEquipOrTrapChess(inst_id=20001, chess_identifier=501)],
        trap_chess=[AutoChessBattleEquipOrTrapChess(inst_id=30001, chess_identifier=601)],
        positions=[
            AutoChessBattleChessPosUnitInfo(
                inst_id=10001,
                position=42,
                direction=Direction.RIGHT,
                chess_type=AutoChessItemType.CHAR,
            )
        ],
        bonds=[
            AutoChessBattleChessBondInfo(
                is_active=True,
                stack_persist_cnt=5,
                stack_tmp_cnt=2,
                bond_identifier=7,
                char_cnt=3,
            )
        ],
        self_choice=(
            AutoChessBattleSelfChoiceInfo(
                options=[AutoChessBattleSpPrepareSlot(unit_id="effect_choice_1", slot_id=0, price=0)],
                id="choice_group_1",
            )
            if with_self_choice
            else None
        ),
        max_deployment_cnt=6,
        effect_enemies=[
            AutoChessBattleEffectEnemyInfo(
                effect_inst_id=9001,
                enemy_id="enemy_1001_gopro",
                count=2,
                fixed_position=15,
                coin=3,
            )
        ],
        round_analytics=AutoChessBattlePreparationRoundAnalytics(
            chess_gained=[AutoChessBattleChessCountInfo(chess_identifier=101, count=2)],
            coin_cost=9,
        ),
        effect_status=AutoChessEffectStatus(
            progress_statuses=[
                AutoChessEffectProgressStatus(
                    inst_id=10001,
                    inst_type=1,
                    tag="garrison_stack",
                    values=[1, 3, 5],
                )
            ]
        ),
        battle_special_effects=[
            AutoChessBattleSpecialEffect(effect_id="eff_band_01", effect_param=100)
        ],
        player_skill_status=AutoChessPlayerSkillStatus(
            skill_id="band_skill_01",
            is_active=True,
            cost=2,
            used_count=1,
            limited_count=3,
            available_round=2,
            unlock_cur_value=5,
            unlock_tar_value=10,
        ),
    )


def _sample_scene_status(*, populated: bool = True) -> AutoChessBattleSceneStatus:
    if not populated:
        return AutoChessBattleSceneStatus(
            ob_uid_index=-1,
            state=AutoChessGameStateType.LOADING,
            round=1,
            force_end_ts=0,
        )
    dep = AutoChessBattlePlayerDeploymentInfo(
        uid_index=0,
        char_chess=[AutoChessBattleCharChess(inst_id=10001, equip_inst_ids=[20001], chess_identifier=101, bond_max_add=0, sold_price=2)],
        equip_chess=[AutoChessBattleEquipOrTrapChess(inst_id=20001, chess_identifier=501)],
        trap_chess=[],
        positions=[AutoChessBattleChessPosUnitInfo(inst_id=10001, position=12, direction=Direction.DOWN, chess_type=AutoChessItemType.CHAR)],
        bonds=[AutoChessBattleChessBondInfo(is_active=True, stack_persist_cnt=1, stack_tmp_cnt=0, bond_identifier=3, char_cnt=2)],
    )
    return AutoChessBattleSceneStatus(
        ob_uid_index=-1,
        state=AutoChessGameStateType.PREPARE,
        round=14,
        force_end_ts=1767000000000,
        runtime_players=[
            AutoChessBattlePlayerRuntimeInfo(
                uid_index=0,
                game_finish=False,
                connect_state=AutoChessPlayerConnectStateType.ONLINE,
                shop_lv=5,
                hp=28,
                state=AutoChessPlayerGameStateType.PREPARATION_NOT_READY,
                streak=4,
                hp_not_changed_streak=3,
                hp_changed_streak=0,
                boss_damage=125000,
            )
        ],
        round_enemies=[
            AutoChessBattleRoundEnemyInfo(enemy_type=1, enemy_key="enemy_1422_lrsldr", action_index=-1, count=4, round=1),
            AutoChessBattleRoundEnemyInfo(enemy_type=2, enemy_key="enemy_1007_slime", action_index=3, count=6, round=2),
        ],
        special_preparation=AutoChessBattleSpPreparationInfo(
            options=[AutoChessBattleSpPrepareSlot(unit_id="chess_char_01", slot_id=0, price=0)],
            players_queue=[AutoChessBattleSpPreparePlayer(uid_index=0, choice=-1)],
            sp_id="sp_round_1",
            fin_ts=1767000030000,
            curr_queue_index=0,
            is_coop_selection=False,
        ),
        preparation_status=[_sample_prep_status(with_self_choice=True)],
        boss_round_detail=AutoChessBattleBossRoundInfo(
            is_hidden_boss=False,
            boss_id="boss_act3_01",
            hp=100,
            group_infos=[
                AutoChessBattleBossBattleGroupInfo(
                    group=BossPlayerGroup.BOSS_PLAYER_GROUP_1,
                    players=[0, 1],
                )
            ],
        ),
        self_battle_infos=[
            AutoChessBattleSelfBattleInfo(
                player_index=0,
                enemy_infos=[
                    AutoChessSelfBattleEnemyInfo(
                        enemy_id="enemy_1422_lrsldr",
                        action_index=-1,
                        effect_inst_id=0,
                        inst_id_list=[50001, 50002],
                    )
                ],
            )
        ],
        help_battle_info=AutoChessBattleHelpBattleInfo(
            escaped_enemies=[
                AutoChessBattleEscapedEnemyInfo(
                    owner_player_index=0,
                    enemy_id="enemy_1422_lrsldr",
                    enemy_inst_id=50002,
                    is_token=False,
                    is_special=True,
                )
            ],
            players=[
                AutoChessBattleHelpBattlePlayerInfo(
                    deployment=dep,
                    char_battle_status_list=[
                        AutoChessBattleCharBattleStatus(inst_id=10001, hp_ratio=85, sp_ratio=50, respawn_ratio=0)
                    ],
                )
            ],
        ),
        boss_battle_info=AutoChessBattleBossBattleInfo(
            group=BossPlayerGroup.BOSS_PLAYER_GROUP_1,
            boss_hp=450000,
            enemy_count=12,
            enemy_group=[
                AutoChessBattleBossEnemyUnitInfo(
                    player_group=BossPlayerGroup.BOSS_PLAYER_GROUP_1,
                    enemy_id="enemy_boss_01",
                    action_index=0,
                    effect_inst_id=0,
                    inst_id_list=[60001],
                )
            ],
            players=[dep],
        ),
        last_battle_result=[AutoChessBattlePlayerLastBattleResult(uid_index=0, hp_cost=-2)],
        settle_battle_result=AutoChessBattleSettleInfo(
            settle_state=AutoChessSettleStateType.SUCCESS,
            boss_records=[
                AutoChessBattleSettleBossSettleRecordInfo(
                    boss_id="boss_act3_01",
                    is_dead=True,
                    is_hidden_boss=False,
                )
            ],
        ),
        global_battle_effects=[AutoChessBattleSpecialEffect(effect_id="global_eff_1", effect_param=42)],
    )


class TestByteArrayPrimitives(unittest.TestCase):
    def test_primitives_and_big_endian_layout(self) -> None:
        w = ByteArrayWriter()
        w.write_bool(True)
        w.write_bool(False)
        w.write_sbyte(-42)
        w.write_byte(200)
        w.write_int16(-1234)
        w.write_uint16(60000)
        w.write_int32(-0x12345678)
        w.write_uint32(0xDEADBEEF)
        w.write_int64(-0x0102030405060708)
        w.write_uint64(0xCAFEBABE11223344)
        w.write_float32(1.5)
        w.write_string("hi")
        w.write_string2("卫戍协议_act3autochess")
        w.write_byte_enum(AutoChessGameStateType.BOSS_BATTLE_RESTART)
        w.write_list([1, 2], lambda wr, v: wr.write_byte(v))
        w.write_str2_dic2({"k1": 10, "k2": 20}, lambda wr, v: wr.write_int32(v))
        w.write_int_dic2({1: "a", 2: "b"}, lambda wr, v: wr.write_string2(v))

        raw = w.to_bytes()
        # Verify exact big-endian prefix bytes
        self.assertEqual(raw[:2], b"\x01\x00")
        self.assertEqual(raw[2:4], bytes([(-42) & 0xFF, 200]))
        self.assertEqual(raw[4:8], struct.pack(">hH", -1234, 60000))

        r = ByteArrayReader(raw)
        self.assertTrue(r.read_bool())
        self.assertFalse(r.read_bool())
        self.assertEqual(r.read_sbyte(), -42)
        self.assertEqual(r.read_byte(), 200)
        self.assertEqual(r.read_int16(), -1234)
        self.assertEqual(r.read_uint16(), 60000)
        self.assertEqual(r.read_int32(), -0x12345678)
        self.assertEqual(r.read_uint32(), 0xDEADBEEF)
        self.assertEqual(r.read_int64(), -0x0102030405060708)
        self.assertEqual(r.read_uint64(), 0xCAFEBABE11223344)
        self.assertAlmostEqual(r.read_float32(), 1.5, places=6)
        self.assertEqual(r.read_string(), "hi")
        self.assertEqual(r.read_string2(), "卫戍协议_act3autochess")
        self.assertEqual(
            r.read_byte_enum(AutoChessGameStateType),
            AutoChessGameStateType.BOSS_BATTLE_RESTART,
        )
        self.assertEqual(r.read_list(lambda rd: rd.read_byte()), [1, 2])
        self.assertEqual(r.read_str2_dic2(lambda rd: rd.read_int32()), {"k1": 10, "k2": 20})
        self.assertEqual(r.read_int_dic2(lambda rd: rd.read_string2()), {1: "a", 2: "b"})
        self.assertEqual(r.bytes_available, 0)

    def test_nullable_uses_uint16_count_prefix(self) -> None:
        """Verify DataStreamUtil.ReadNullable<T> @ 0x4770490 uses 2-byte uint16 count."""
        w_none = ByteArrayWriter()
        w_none.write_nullable(None)
        self.assertEqual(w_none.to_bytes(), b"\x00\x00")
        self.assertIsNone(ByteArrayReader(w_none.to_bytes()).read_nullable(AutoChessBattleSpecialEffect.read))

        eff = AutoChessBattleSpecialEffect(effect_id="e1", effect_param=7)
        w_some = ByteArrayWriter()
        w_some.write_nullable(eff)
        raw = w_some.to_bytes()
        self.assertEqual(raw[:2], b"\x00\x01")
        self.assertEqual(ByteArrayReader(raw).read_nullable(AutoChessBattleSpecialEffect.read), eff)

    def test_range_and_eof_errors(self) -> None:
        w = ByteArrayWriter()
        with self.assertRaises(CodecError):
            w.write_byte(256)
        with self.assertRaises(CodecError):
            w.write_sbyte(128)
        with self.assertRaises(CodecError):
            w.write_int16(40000)
        with self.assertRaises(CodecError):
            w.write_string("x" * 256)
        with self.assertRaises(CodecError):
            ByteArrayReader(b"\x00\x01").read_int32()


class TestGoldenWireTraps(unittest.TestCase):
    """Byte-exact checks for every reordered/narrowed wire layout verified from disassembly."""

    def test_common_join_dn_reordered_fields(self) -> None:
        msg = CommonJoinDn(svr_time=1700000000, ret_code=CommonProtocolRetCode.OK, reason="")
        raw = encode_payload(MsgId.COMMON_JOIN_DN, msg)
        # Exact layout: [int64 svr_time][int32 ret_code][uint16 len=0]
        expected = struct.pack(">qiH", 1700000000, 0, 0)
        self.assertEqual(raw, expected)
        decoded, req_id = decode_packet(MsgId.COMMON_JOIN_DN, raw)
        self.assertIsNone(req_id)
        self.assertEqual(decoded, msg)

    def test_store_good_info_reordered_fields(self) -> None:
        good = AutoChessBattleStoreGoodInfo(slot_id=2, price=5, chess_identifier=310, is_frozen=True)
        # Exact layout: [u8 slot_id][u8 price][i16 chess_identifier][u8 is_frozen]
        self.assertEqual(good.encode(), struct.pack(">BBhB", 2, 5, 310, 1))
        self.assertEqual(AutoChessBattleStoreGoodInfo.decode(good.encode()), good)

    def test_chess_bond_info_reordered_fields(self) -> None:
        bond = AutoChessBattleChessBondInfo(
            is_active=True,
            stack_persist_cnt=10,
            stack_tmp_cnt=3,
            bond_identifier=14,
            char_cnt=4,
        )
        # Exact layout: [u8 is_active][i16 persist][i16 tmp][u8 bond_id][u8 char_cnt]
        self.assertEqual(bond.encode(), struct.pack(">BhhBB", 1, 10, 3, 14, 4))
        self.assertEqual(AutoChessBattleChessBondInfo.decode(bond.encode()), bond)

    def test_chess_pos_unit_info_reordered_fields(self) -> None:
        pos = AutoChessBattleChessPosUnitInfo(
            inst_id=1001,
            position=55,
            direction=Direction.LEFT,
            chess_type=AutoChessItemType.EQUIP,
        )
        # Exact layout: [i32 inst_id][i32 position][u8 direction][u8 chess_type]
        self.assertEqual(pos.encode(), struct.pack(">iiBB", 1001, 55, 3, 1))
        self.assertEqual(AutoChessBattleChessPosUnitInfo.decode(pos.encode()), pos)

    def test_banned_unit_int16_list(self) -> None:
        bu = BannedUnit(bond_id="bond_a", chess_identifier=[101, 202])
        expected = struct.pack(">H", 6) + b"bond_a" + struct.pack(">Hhh", 2, 101, 202)
        self.assertEqual(bu.encode(), expected)
        self.assertEqual(BannedUnit.decode(expected), bu)

    def test_boss_group_info_byte_list(self) -> None:
        bg = AutoChessBattleBossBattleGroupInfo(group=BossPlayerGroup.BOSS_PLAYER_GROUP_2, players=[0, 2])
        expected = struct.pack(">BHBB", 2, 2, 0, 2)
        self.assertEqual(bg.encode(), expected)
        self.assertEqual(AutoChessBattleBossBattleGroupInfo.decode(expected), bg)

    def test_round_enemy_negative_action_index(self) -> None:
        re_info = AutoChessBattleRoundEnemyInfo(
            enemy_type=1, enemy_key="e1", action_index=-1, count=3, round=2
        )
        raw = re_info.encode()
        self.assertEqual(raw, struct.pack(">BH2sBBB", 1, 2, b"e1", 0xFF, 3, 2))
        self.assertEqual(AutoChessBattleRoundEnemyInfo.decode(raw), re_info)

    def test_rrp_framing_shop_buy_up_and_resp_dn(self) -> None:
        # C->S 317 (RRP)
        up = ShopBuyChessUp(slot_id=3, is_special=True)
        frame = encode_packet(MsgId.SHOP_BUY_CHESS_UP, up, req_id=42)
        # Header: payload_len=6 (4B req_id + 1B slot_id + 1B is_special), msg_id=317
        self.assertEqual(frame, struct.pack(">IIiBB", 6, 317, 42, 3, 1))
        res = decode_frame(frame)
        self.assertIsNotNone(res)
        mid, decoded, req_id, consumed = res  # type: ignore[misc]
        self.assertEqual(mid, 317)
        self.assertEqual(decoded, up)
        self.assertEqual(req_id, 42)
        self.assertEqual(consumed, len(frame))

        # S->C 354 FAIL with None prep_status (RRP)
        dn_fail = PreparationStatusResp(
            code=PreparationStatusRespRetCode.FAIL, preparation_status=None
        )
        fail_frame = encode_packet(MsgId.PREPARATION_STATUS_RESP, dn_fail, req_id=42)
        # payload_len = 4 (req_id) + 1 (code) + 2 (nullable uint16=0) = 7
        self.assertEqual(fail_frame, struct.pack(">IIiBH", 7, 354, 42, 1, 0))
        mid2, dec2, req2, _ = decode_frame(fail_frame)  # type: ignore[misc]
        self.assertEqual((mid2, dec2, req2), (354, dn_fail, 42))

        # S->C 354 SUC with populated prep_status (RRP)
        dn_ok = PreparationStatusResp(
            code=PreparationStatusRespRetCode.SUC,
            preparation_status=_sample_prep_status(with_self_choice=False),
        )
        ok_frame = encode_packet(MsgId.PREPARATION_STATUS_RESP, dn_ok, req_id=99)
        mid3, dec3, req3, _ = decode_frame(ok_frame)  # type: ignore[misc]
        self.assertEqual((mid3, dec3, req3), (354, dn_ok, 99))

        # Missing req_id on RRP must fail loudly
        with self.assertRaises(CodecError):
            encode_packet(MsgId.SHOP_BUY_CHESS_UP, up)
        # Unexpected req_id on non-RRP must fail loudly
        with self.assertRaises(CodecError):
            encode_packet(MsgId.SHOP_REFRESH_UP, ShopRefreshUp(), req_id=1)


class TestFrameBuffer(unittest.TestCase):
    def test_streaming_split_and_coalesced_frames(self) -> None:
        f1 = encode_packet(MsgId.HEART_BEAT, HeartBeatUp(seq=1, time=1000))
        f2 = encode_packet(MsgId.SHOP_BUY_CHESS_UP, ShopBuyChessUp(slot_id=0, is_special=False), req_id=7)
        f3 = encode_packet(MsgId.PAUSE_UP, PauseUp())
        stream = f1 + f2 + f3

        fb = FrameBuffer()
        out = []
        # Feed 3 bytes at a time
        for idx in range(0, len(stream), 3):
            fb.feed(stream[idx : idx + 3])
            out.extend(fb.pop_frames())
        self.assertEqual(len(fb), 0)
        self.assertEqual(len(out), 3)
        self.assertEqual(decode_packet(*out[0]), (HeartBeatUp(seq=1, time=1000), None))
        self.assertEqual(decode_packet(*out[1]), (ShopBuyChessUp(slot_id=0, is_special=False), 7))
        self.assertEqual(decode_packet(*out[2]), (PauseUp(), None))

    def test_try_decode_frame_incomplete(self) -> None:
        f = encode_frame(MsgId.QUIT_UP, b"")
        self.assertEqual(len(f), HEAD_SIZE)
        self.assertIsNone(try_decode_frame(f[:-1]))
        self.assertEqual(try_decode_frame(f), (MsgId.QUIT_UP, b"", HEAD_SIZE))


class TestAll53MessagesRoundtrip(unittest.TestCase):
    def test_registry_covers_all_53_msg_ids(self) -> None:
        self.assertEqual(len(MsgId), 53)
        self.assertEqual(set(MSG_ID_TO_CLASS.keys()), {int(m) for m in MsgId})

    def test_roundtrip_every_message(self) -> None:
        all_state_populated = AllStateSyncDn(
            all_state_sync_data=AutoChessBattleAllStateSyncData(
                mode_id="mode_single_1",
                stage_id="level_act3autochess_m01",
                boss_id="boss_act3_01",
                hidden_boss_id="boss_act3_hidden_01",
                stage_seed=987654321,
                uid_index=0,
                banned_bonds=["bond_banned_1"],
                static_players=[
                    AutoChessBattlePlayerStaticInfo(
                        uid="arkstudio_p0",
                        index=0,
                        squad=[
                            AutoChessBattleSquadSlot(
                                chess_id="chess_char_1_a",
                                char_id="char_002_amiya",
                                tmpl_id="",
                                cultivate_effect_id="cult_1",
                                current_equip="uniequip_002_amiya",
                                skin_id="char_002_amiya#1",
                                type=1,
                                potential_rank=5,
                                skill_index=2,
                                bond_list=["bond_caster", "bond_rhodes"],
                                is_banned=False,
                            )
                        ],
                        band_id="band_01",
                        card_info=AutoChessBattlePlayerCardInfo(
                            nick_name="Doctor",
                            nick_number="0001",
                            avatar_type="ICON",
                            avatar_id="avatar_def_01",
                            secretary="char_002_amiya",
                            secretary_skin_id="char_002_amiya#1",
                            secretary_skin_sp=False,
                            level=120,
                            name_card_skin="nc_01",
                            name_card_skin_tmpl=1,
                        ),
                        auto_chess_skin="ac_n_initial",
                        banned_units=[BannedUnit(bond_id="bond_x", chess_identifier=[11, 22])],
                    )
                ],
                scene_detail=_sample_scene_status(populated=True),
                enemy_types=["type_a", "type_b"],
            )
        )

        cases: list[tuple[MsgId, object, int | None]] = [
            (MsgId.HEART_BEAT, HeartBeatUp(seq=12, time=1767000000123), None),
            (MsgId.HEART_BEAT_RET, HeartBeatDn(seq=12, time=1767000000125), None),
            (MsgId.COMMON_JOIN_UP, CommonJoinUp(uid="p0", svr_id="scene_1", svr_token="tok"), None),
            (MsgId.COMMON_JOIN_DN, CommonJoinDn(svr_time=1767000000, ret_code=CommonProtocolRetCode.OK, reason="ok"), None),
            (MsgId.QUIT_UP, BattleQuitUp(), None),
            (MsgId.PLAYER_KICK_DN, PlayerKickDn(reason=AutoChessBattleSceneEndReasonType.SCENE_END_QUITE), None),
            (MsgId.ALL_STATE_SYNC_DN, AllStateSyncDn(), None),
            (MsgId.ALL_STATE_SYNC_DN, all_state_populated, None),
            (MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=_sample_scene_status(populated=False)), None),
            (MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=_sample_scene_status(populated=True)), None),
            (
                MsgId.LOADING_READY_UP,
                LoadingReadyUp(
                    round_enemies=[
                        AutoChessBattleRoundEnemyInfo(enemy_type=0, enemy_key="enemy_1001_gopro", action_index=-1, count=5, round=1),
                        AutoChessBattleRoundEnemyInfo(enemy_type=1, enemy_key="enemy_1422_lrsldr", action_index=2, count=3, round=2),
                    ]
                ),
                None,
            ),
            (MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=_sample_prep_status(with_self_choice=False)), None),
            (MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=_sample_prep_status(with_self_choice=True)), None),
            (MsgId.PREPARATION_READY_UP, PreparationReadyUp(ready_type=AutoChessBattlePreparationReadyType.READY), None),
            (
                MsgId.PLAYER_STATUS_DN,
                PlayerStatusDn(
                    player_status=[
                        AutoChessBattlePlayerRuntimeInfo(
                            uid_index=0,
                            game_finish=False,
                            connect_state=AutoChessPlayerConnectStateType.ONLINE,
                            shop_lv=3,
                            hp=25,
                            state=AutoChessPlayerGameStateType.PREPARATION_READY,
                            streak=2,
                            hp_not_changed_streak=2,
                            hp_changed_streak=0,
                            boss_damage=0,
                        )
                    ]
                ),
                None,
            ),
            (
                MsgId.SELF_BATTLE_FINISH_UP,
                SelfBattleFinishUp(
                    round=3,
                    from_rejoin=False,
                    escaped_inst_ids=[50002],
                    escaped_token_inst_ids=[],
                    killed_insts=[
                        AutoChessSelfBattleKillRecord(
                            enemy_inst_id=50001,
                            attacker_inst_id=10001,
                            damage_src=AutoChessBattleDamageSrcType.CHAR,
                        )
                    ],
                    char_battle_status_list=[
                        AutoChessBattleCharBattleStatus(inst_id=10001, hp_ratio=90, sp_ratio=100, respawn_ratio=0)
                    ],
                ),
                None,
            ),
            (
                MsgId.HELP_BATTLE_FINISH_UP,
                HelpBattleFinishUp(
                    round=3,
                    from_rejoin=False,
                    escaped_enemies=[
                        AutoChessBattleEscapedEnemyInfo(
                            owner_player_index=0,
                            enemy_id="enemy_1001_gopro",
                            enemy_inst_id=50002,
                            is_token=False,
                            is_special=False,
                        )
                    ],
                    kill_infos=[
                        AutoChessHelpBattleKillInfo(
                            killed_by_player=0,
                            killed_enemy_info=AutoChessBattleEscapedEnemyInfo(
                                owner_player_index=1,
                                enemy_id="enemy_1002_nsabr",
                                enemy_inst_id=50009,
                                is_token=False,
                                is_special=True,
                            ),
                            attacker_inst_id=10001,
                            damage_src=AutoChessBattleDamageSrcType.TRAP,
                        )
                    ],
                ),
                None,
            ),
            (MsgId.SHOP_REFRESH_UP, ShopRefreshUp(), None),
            (MsgId.SHOP_BUY_CHESS_UP, ShopBuyChessUp(slot_id=2, is_special=False), 101),
            (MsgId.SHOP_FROZE_UP, ShopFrozeUp(is_frozen=True), None),
            (MsgId.SHOP_FROZE_DN, ShopFrozeDn(uid_idx=0, is_frozen=True), None),
            (MsgId.SHOP_UPGRADE_UP, ShopUpgradeUp(), None),
            (MsgId.USE_EQUIP_UP, UseEquipUp(char_chess_inst_id=10001, equip_chess_inst_id=20001, is_change_equip=True, unload_inst_id=20000), None),
            (MsgId.DESTROY_CHESS_UP, DestroyChessUp(chess_inst_id=10001, chess_type=AutoChessItemType.CHAR), None),
            (
                MsgId.CHANGE_POSITION_UP,
                ChangePositionUp(
                    deploy_count=1,
                    unit_position_info=[
                        AutoChessBattleChessPosUnitInfo(
                            inst_id=10001,
                            position=23,
                            direction=Direction.UP,
                            chess_type=AutoChessItemType.CHAR,
                        )
                    ],
                ),
                None,
            ),
            (
                MsgId.CHANGE_POSITION_DN,
                ChangePositionDn(
                    board_status=AutoChessBattleBoardStatus(
                        uid_index=0,
                        positions=[
                            AutoChessBattleChessPosUnitInfo(
                                inst_id=10001,
                                position=23,
                                direction=Direction.UP,
                                chess_type=AutoChessItemType.CHAR,
                            )
                        ],
                        updated_bonds=[
                            AutoChessBattleChessBondInfo(
                                is_active=True,
                                stack_persist_cnt=1,
                                stack_tmp_cnt=0,
                                bond_identifier=4,
                                char_cnt=2,
                            )
                        ],
                    )
                ),
                None,
            ),
            (MsgId.SP_PREPARATION_PICK_UP, SpPreparationPickUp(slot_id=1), None),
            (
                MsgId.SP_PREPARATION_PICK_DN,
                SpPreparationPickDn(
                    update_info=AutoAutoChessBattleSpPreparationUpdateInfo(
                        player_choice=AutoChessBattleSpPreparePlayer(uid_index=0, choice=1),
                        fin_ts=1767000060000,
                        curr_queue_index=1,
                    )
                ),
                None,
            ),
            (MsgId.SELF_CHOICE_PICK_UP, SelfChoicePickUp(slot_id=0), None),
            (
                MsgId.SELF_BATTLE_KILL_ENEMY_UP,
                SelfBattleKillEnemyUp(
                    record=AutoChessSelfBattleKillRecord(
                        enemy_inst_id=50001,
                        attacker_inst_id=10001,
                        damage_src=AutoChessBattleDamageSrcType.CHAR,
                    )
                ),
                None,
            ),
            (MsgId.SELF_BATTLE_ENEMY_ESCAPE_UP, SelfBattleEnemyEscapeUp(enemy_inst_id=50002, is_token=True), None),
            (
                MsgId.SELF_BATTLE_ADD_BOND_UP,
                SelfBattleAddBondUp(
                    source_inst_id=10001,
                    req_seq=7,
                    bond_add_infos=[
                        AutoChessSelfBattleBondAddInfo(
                            is_temp=False,
                            bond_identifier=5,
                            add_count=1,
                            total_count=12,
                        )
                    ],
                ),
                None,
            ),
            (
                MsgId.ACTION_UP,
                ActionUp(
                    seq=150,
                    uid_index=0,
                    actions=[
                        AutoChessBattleStepActionData(
                            operate=AutoChessBattleStepActionOperate.COST_BOSS_HP,
                            param_list=[3500, 10001],
                        ),
                        AutoChessBattleStepActionData(
                            operate=AutoChessBattleStepActionOperate.ADD_BOND_LAYER,
                            param_list=[5, 1],
                        ),
                    ],
                ),
                None,
            ),
            (MsgId.HISTORY_UP, HistoryUp(seq=100), None),
            (
                MsgId.HISTORY_DN,
                HistoryDn(
                    steps=[
                        AutoChessBattleStepData(
                            seq=101,
                            duration=50,
                            actions=[
                                AutoChessBattleStepActionData(
                                    operate=AutoChessBattleStepActionOperate.BOSS_STATE_CHANGED,
                                    param_list=[446500],
                                )
                            ],
                        )
                    ]
                ),
                None,
            ),
            (
                MsgId.STEP_DN,
                StepDn(
                    step_data=AutoChessBattleStepData(
                        seq=151,
                        duration=50,
                        actions=[
                            AutoChessBattleStepActionData(
                                operate=AutoChessBattleStepActionOperate.BOSS_STATE_CHANGED,
                                param_list=[446500, 0],
                            ),
                            AutoChessBattleStepActionData(
                                operate=AutoChessBattleStepActionOperate.BATTLE_STATE_CHANGED,
                                param_list=[1],
                            ),
                        ],
                    )
                ),
                None,
            ),
            (
                MsgId.USE_MAGIC_UP,
                UseMagicUp(
                    inst_id=30001,
                    deploy_count=1,
                    unit_position_info=[
                        AutoChessBattleChessPosUnitInfo(
                            inst_id=30001,
                            position=10,
                            direction=Direction.INVALID,
                            chess_type=AutoChessItemType.MAGIC,
                        )
                    ],
                ),
                None,
            ),
            (
                MsgId.PREPARATION_STATUS_RESP,
                PreparationStatusResp(
                    code=PreparationStatusRespRetCode.SUC,
                    preparation_status=_sample_prep_status(with_self_choice=True),
                ),
                101,
            ),
            (MsgId.OBSERVE_UP, ObserveUp(ob_index=1), None),
            (MsgId.CANCEL_OBSERVE_UP, CancelObserveUp(), None),
            (MsgId.DEAD_AUTO_OB_UP, DeadAutoObUp(), 202),
            (
                MsgId.DEAD_AUTO_OB_DN,
                DeadAutoObDn(
                    ob_index=1,
                    state=AutoChessGameStateType.PREPARE,
                    preparation=_sample_prep_status(with_self_choice=False),
                ),
                202,
            ),
            (MsgId.SETTLE_LIKE_UP, SettleLikeUp(uid="p1"), None),
            (MsgId.SETTLE_LIKE_DN, SettleLikeDn(uid="p1"), None),
            (MsgId.CHAT_REQ, ChatReqUp(emoji_group="basic", emoji_id="emoji_01"), None),
            (MsgId.CHAT_DN, ChatDn(body=AutoChessChatData(uid="p0", emoji_group="basic", emoji_id="emoji_01")), None),
            (MsgId.BROADCAST_UP, BroadcastUp(u_idx=0, broadcast_id="bc_golden", str_params=["amiya"]), None),
            (
                MsgId.BROADCAST_DN,
                BroadcastDn(body=AutoChessBroadcast(u_idx=0, broadcast_id_code=12, str_params=["amiya"], int_params=[3])),
                None,
            ),
            (
                MsgId.HELP_BATTLE_KILL_ENEMY_UP,
                HelpBattleKillEnemyUp(
                    enemy_inst_id=50002,
                    is_token=False,
                    killed_by_player=0,
                    attacker_inst_id=10001,
                    damage_src=AutoChessBattleDamageSrcType.CHAR,
                ),
                None,
            ),
            (MsgId.HELP_BATTLE_ENEMY_ESCAPE_UP, HelpBattleEnemyEscapeUp(enemy_inst_id=50002, is_token=False), None),
            (
                MsgId.SELF_BATTLE_INFO_UP,
                SelfBattleInfoUp(
                    round=3,
                    char_battle_status_list=[
                        AutoChessBattleCharBattleStatus(inst_id=10001, hp_ratio=100, sp_ratio=35, respawn_ratio=0)
                    ],
                    char_battle_info_list=[
                        AutoChessBattleInfoCheckMeta(inst_id=10001, atk=850, atk_speed=100)
                    ],
                ),
                None,
            ),
            (MsgId.PAUSE_UP, PauseUp(), None),
            (MsgId.RESUME_UP, ResumeUp(), None),
            (
                MsgId.USE_PLAYER_SKILL_UP,
                UsePlayerSkillUp(target_type=PlayerSkillTargetType.COMMON_CHESS, int_params=[10001]),
                None,
            ),
            (MsgId.QUICK_VIEW_UP, QuickViewUp(), None),
            (
                MsgId.QUICK_VIEW_DN,
                QuickViewDn(
                    view_contents=[
                        AutoChessBattleQuickViewContent(
                            uid_index=0,
                            char_chess=[AutoChessBattleCharChess(inst_id=10001, equip_inst_ids=[], chess_identifier=101, bond_max_add=0, sold_price=2)],
                            equip_chess=[AutoChessBattleEquipOrTrapChess(inst_id=20001, chess_identifier=501)],
                            bonds=[AutoChessBattleChessBondInfo(is_active=True, stack_persist_cnt=1, stack_tmp_cnt=0, bond_identifier=1, char_cnt=2)],
                        )
                    ]
                ),
                None,
            ),
        ]

        seen_ids: set[int] = set()
        for mid, msg, req_id in cases:
            seen_ids.add(int(mid))
            with self.subTest(msg_id=int(mid), cls=type(msg).__name__):
                frame = encode_packet(mid, msg, req_id=req_id)
                res = decode_frame(frame)
                self.assertIsNotNone(res)
                out_mid, out_msg, out_req_id, consumed = res  # type: ignore[misc]
                self.assertEqual(consumed, len(frame))
                self.assertEqual(out_mid, int(mid))
                self.assertEqual(out_msg, msg)
                self.assertEqual(out_req_id, req_id)
                if int(mid) in RRP_MSG_IDS:
                    self.assertIsNotNone(out_req_id)
                else:
                    self.assertIsNone(out_req_id)

        # Ensure literally ALL 53 MsgIds were roundtrip-tested!
        self.assertEqual(seen_ids, {int(m) for m in MsgId})


if __name__ == "__main__":
    unittest.main()
