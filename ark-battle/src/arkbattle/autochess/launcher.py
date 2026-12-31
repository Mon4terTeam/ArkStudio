"""High-level Local AutoChess Launcher managing TCP server + AB preload + ArkStudioPlayer.

Provides:
  - ``build_autochess_battle_spec(...)``: builds a complete ``BattleSpec`` with
    AutoChess direct-boot config, wave levels, shop traps, and optional client-side
    in-battle custom overrides (injected via ``pre_lua`` before ``AutoChessDataCenter.Start``).
  - ``AutoChessSession``: context-managed session pairing ``AutoChessServerThread``
    with a live ``BattleSession`` (headless or GUI) for both interactive play and
    automated 30 Hz verification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any, Collection, Mapping, Sequence

from arkbattle.autochess.catalog import AutoChessCatalog, _deep_merge
from arkbattle.autochess.effects import EffectRuleOverride
from arkbattle.autochess.server import (
    AutoChessServerConfig,
    AutoChessServerThread,
)
from arkbattle.prepare import BattleSpec
from arkbattle.session import BattleSession

if TYPE_CHECKING:
    from arkbattle.packs.assembler import AssembledLaunch


# ---------------------------------------------------------------------------
# Client-side ActivityDB blackboard/bond/garrison Lua override builder
# ---------------------------------------------------------------------------


_ALLOWED_CLIENT_OVERRIDE_SECTIONS: frozenset[str] = frozenset(
    {
        "effect_buffs",
        "garrison_blackboards",
        "garrison_defs",
        "char_chess_garrisons",
        "char_chess_bonds",
        "char_chess_descs",
        "diy_char_bonds",
        "char_chess_upgrade_num",
        "bond_overrides",
        "effect_info_overrides",
        "effect_desc_param_overrides",
        "band_overrides",
        "diy_char_garrisons",
        "custom_enemy_difficulty_effects",
        "wave_score_overrides",
        "boss_blood_overrides",
    }
)


def _sanitize_json_safe(value: Any, *, depth: int = 0) -> Any:
    """Recursively validate that a remote override value contains only JSON-safe finite data."""
    if depth > 8:
        raise ValueError("远程覆盖配置嵌套层级过深")
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"远程覆盖配置包含非法浮点数值: {value}")
        return value
    if isinstance(value, (list, tuple)):
        return [_sanitize_json_safe(item, depth=depth + 1) for item in value]
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise ValueError(f"远程覆盖配置键名必须为字符串: {type(k).__name__}")
            out[k] = _sanitize_json_safe(v, depth=depth + 1)
        return out
    raise ValueError(f"远程覆盖配置包含不支持的类型: {type(value).__name__}")


def validate_remote_client_overrides(raw: Any) -> dict[str, Any]:
    """Strictly allowlist safe ActivityDB override sections & verify JSON-safe values."""
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError("远程 client_overrides 必须是 JSON 对象")
    out: dict[str, Any] = {}
    for sec_key, sec_val in raw.items():
        if not isinstance(sec_key, str) or sec_key not in _ALLOWED_CLIENT_OVERRIDE_SECTIONS:
            continue
        if sec_val is None:
            continue
        if not isinstance(sec_val, Mapping):
            raise ValueError(f"远程 client_overrides.{sec_key} 必须是 JSON 对象")
        out[sec_key] = _sanitize_json_safe(sec_val, depth=1)
    return out


def resolve_remote_pre_lua(join_info: Mapping[str, Any]) -> tuple[str, bool]:
    """Safely synthesize client pre_lua from remote ``join_info``.

    Returns ``(pre_lua_str, has_raw_script)``:
      - If ``client_overrides`` is present as a Mapping, base Lua is synthesized LOCALLY
        from allowlisted ActivityDB overrides (ignoring raw ``pre_lua``); non-empty
        ``extra_pre_lua`` is appended with ``has_raw_script = True``.
      - Else if legacy ``pre_lua`` (or ``extra_pre_lua``) is non-empty, returns it with
        ``has_raw_script = True`` so the caller's trust gate MUST approve it.
      - Else returns ``("", False)``.
    """
    raw_extra = join_info.get("extra_pre_lua")
    if raw_extra is not None and not isinstance(raw_extra, str):
        raise ValueError("远程 extra_pre_lua 必须是字符串")
    extra_lua = str(raw_extra or "")

    if "client_overrides" in join_info and join_info["client_overrides"] is not None:
        raw_ov = join_info["client_overrides"]
        if not isinstance(raw_ov, Mapping):
            raise ValueError("远程 client_overrides 必须是 JSON 对象")
        safe_ov = validate_remote_client_overrides(raw_ov)
        parts: list[str] = []
        if safe_ov:
            parts.append(build_client_override_lua(safe_ov))
        has_raw = bool(extra_lua.strip())
        if has_raw:
            parts.append(extra_lua)
        return "\n".join(parts), has_raw

    if extra_lua.strip():
        return extra_lua, True
    raw_pre = join_info.get("pre_lua")
    if isinstance(raw_pre, str) and raw_pre.strip():
        return raw_pre, True
    return "", False


def _lua_quote_str(s: str) -> str:
    """Quote a Python string as a valid Lua string literal without JSON ``\\uXXXX`` escapes."""
    out: list[str] = ['"']
    for ch in s:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif code < 0x20 or code == 0x7F:
            out.append(f"\\{code:03d}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _py_to_lua(value: Any) -> str:
    """Serialize a Python primitive/list/dict into a pure Lua literal (no cjson needed)."""
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return repr(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Lua 序列化不支持非有限浮点数: {value}")
        return repr(value)
    if isinstance(value, str):
        return _lua_quote_str(value)
    if isinstance(value, (list, tuple)):
        return "{" + ", ".join(_py_to_lua(x) for x in value) + "}"
    if isinstance(value, Mapping):
        parts = []
        for k, v in value.items():
            parts.append(f"[{_lua_quote_str(str(k))}] = {_py_to_lua(v)}")
        return "{" + ", ".join(parts) + "}"
    return _lua_quote_str(str(value))


def build_client_override_lua(client_overrides: Mapping[str, Any] | None) -> str:
    """Generate a pre-battle XLua snippet mutating in-memory ``ActAutoChessData``.

    Hooks ``AutoChessDataCenter.Start`` via ``xlua.util.hotfix_ex`` so right after
    ``AutoChessDataCenter.Start()`` resolves ``self.actData`` (avoiding XLua's
    generic reflection limitation on ``VersionPatchData<ActAutoChessData>``), we
    mutate ``effectBuffInfoDataDict``, ``garrisonDataDict``, ``bondInfoDict``, and
    ``bandDataListDict`` in-place before any shop/prep/combat logic executes.

    Supported schema::

        {
            "effect_buffs": {
                "bondeffect_yan_2": {
                    "atk_base": 1.50,      # updates/assigns blackboard key across all buff entries
                    "0:atk_per_stack": 0.05 # or target specific buff index 0
                }
            },
            "garrison_blackboards": {
                "garrison_40_a": {"atk": 0.05}
            },
            "bond_overrides": {
                "yanShip": {"activeCount": 2, "maxInactiveBondCount": 3}
            },
            "band_overrides": {
                "band_amiya": {"totalHp": 40}
            }
        }
    """
    if not client_overrides:
        return ""
    lua_cfg = _py_to_lua(client_overrides)
    return f"""
local __ac_ov_cfg = {lua_cfg}
local function __ac_apply_bb(bb, updates)
  if bb == nil or updates == nil then return 0 end
  local changed = 0
  for k, v in pairs(updates) do
    if type(v) == 'number' then
      bb:Assign(tostring(k), v)
      changed = changed + 1
    elseif type(v) == 'string' then
      bb:Assign(tostring(k), v)
      changed = changed + 1
    elseif type(v) == 'boolean' then
      bb:Assign(tostring(k), v and 1.0 or 0.0)
      changed = changed + 1
    end
  end
  return changed
end

local function __ac_clone_bb(tmpl_bb)
  local bb = CS.Torappu.Blackboard()
  if tmpl_bb ~= nil then
    local cnt = tmpl_bb.Count or 0
    for i = 0, cnt - 1 do
      local p = tmpl_bb[i]
      if p ~= nil and p.key ~= nil then
        if p.valueStr ~= nil and p.valueStr ~= '' then
          bb:Assign(p.key, p.valueStr)
        else
          bb:Assign(p.key, p.value)
        end
      end
    end
  end
  return bb
end

_G.__ark_ac_wave_score_cfg = nil
_G.__ark_ac_wave_score_debug = {{}}
local __ac_wave_score_hook_active = false
if type(__ac_ov_cfg) == 'table' and type(__ac_ov_cfg.wave_score_overrides) == 'table' then
  local ws = __ac_ov_cfg.wave_score_overrides
  _G.__ark_ac_wave_score_cfg = ws
  local has_round_scores = type(ws.round_scores) == 'table' and next(ws.round_scores) ~= nil
  local has_round_scales = type(ws.round_scales) == 'table' and next(ws.round_scales) ~= nil
  local need_scale = has_round_scores or has_round_scales or (tonumber(ws.global_scale) or 1.0) ~= 1.0
  if need_scale then
    if _G.__ark_ac_wave_score_hooked then
      __ac_wave_score_hook_active = true
    else
      local ok_ws_hook, err_ws_hook = pcall(function()
        local gen_cls = CS.Torappu.Battle.AutoChess.AutoChessLevelEnemyManager.RandomEnemyGenerater
        pcall(function() xlua.private_accessible(gen_cls) end)
        local util = require('xlua.util')
        local function __iter_len(col)
          if col == nil then return 0 end
          local ok_c, c = pcall(function() return col.Count end)
          if ok_c and type(c) == 'number' then return c end
          local ok_l, l = pcall(function() return col.Length end)
          if ok_l and type(l) == 'number' then return l end
          return 0
        end
        util.hotfix_ex(gen_cls, '_DoReplaceLevelDataClient', function(self, levelData, round)
          _G.__ark_ac_gen_round = round
          _G.__ark_ac_gen_scale = 1.0
          _G.__ark_ac_gen_measuring = false
          local wcfg = _G.__ark_ac_wave_score_cfg
          local rkey = tostring(round)
          if type(wcfg) == 'table' then
            local target_score = (type(wcfg.round_scores) == 'table') and tonumber(wcfg.round_scores[rkey]) or nil
            if target_score ~= nil then
              if target_score <= 0 then
                _G.__ark_ac_gen_scale = 0.0001
                _G.__ark_ac_wave_score_debug[rkey] = {{ round = round, target = target_score, base = 0, scale = 0.0001 }}
              elseif levelData ~= nil and levelData.waves ~= nil then
                _G.__ark_ac_gen_measuring = true
                local base_total = 0.0
                local slot_cnt = 0
                local ok_m, _ = pcall(function()
                  local wn = __iter_len(levelData.waves)
                  for wi = 0, wn - 1 do
                    local wv = levelData.waves[wi]
                    if wv ~= nil and wv.fragments ~= nil then
                      local fn = __iter_len(wv.fragments)
                      for fi = 0, fn - 1 do
                        local frag = wv.fragments[fi]
                        if frag ~= nil and frag.actions ~= nil then
                          local an = __iter_len(frag.actions)
                          for ai = 0, an - 1 do
                            local act = frag.actions[ai]
                            if act ~= nil and act.key ~= nil and (act.count or 0) > 0 then
                              local at_s = tostring(act.actionType or '')
                              if at_s == 'SPAWN' or at_s == '0' or string.sub(at_s, 1, 6) == 'SPAWN:' then
                                local ok_t, is_tmpl = pcall(function() return self:_IsTemplateEnemy(act.key) end)
                                if ok_t and is_tmpl then
                                  local ok_b, bval = pcall(function() return self:_CalculateActionBattleEffectiveness(levelData, act) end)
                                  if ok_b and type(bval) == 'number' and bval > 0 then
                                    base_total = base_total + bval
                                    slot_cnt = slot_cnt + 1
                                  end
                                end
                              end
                            end
                          end
                        end
                      end
                    end
                  end
                end)
                _G.__ark_ac_gen_measuring = false
                if ok_m and base_total > 0 then
                  local sc = target_score / base_total
                  _G.__ark_ac_gen_scale = sc
                  _G.__ark_ac_wave_score_debug[rkey] = {{ round = round, slots = slot_cnt, base = base_total, target = target_score, scale = sc }}
                else
                  _G.__ark_ac_wave_score_debug[rkey] = {{ round = round, slots = slot_cnt, base = base_total, target = target_score, scale = 1.0, ok_m = ok_m }}
                end
              end
            else
              local rs = (type(wcfg.round_scales) == 'table') and tonumber(wcfg.round_scales[rkey]) or nil
              _G.__ark_ac_gen_scale = rs or tonumber(wcfg.global_scale) or 1.0
              _G.__ark_ac_wave_score_debug[rkey] = {{ round = round, scale = _G.__ark_ac_gen_scale }}
            end
          end
          local ok_call, err_call = pcall(function()
            self:_DoReplaceLevelDataClient(levelData, round)
          end)
          _G.__ark_ac_gen_round = nil
          _G.__ark_ac_gen_scale = nil
          _G.__ark_ac_gen_measuring = false
          if not ok_call then
            error(err_call)
          end
        end)
        util.hotfix_ex(gen_cls, '_CalculateActionBattleEffectiveness', function(self, levelData, actionData)
          local base = self:_CalculateActionBattleEffectiveness(levelData, actionData)
          if _G.__ark_ac_gen_measuring then
            return base
          end
          local scale = tonumber(_G.__ark_ac_gen_scale) or 1.0
          return base * scale
        end)
      end)
      if ok_ws_hook then
        _G.__ark_ac_wave_score_hooked = true
        __ac_wave_score_hook_active = true
      else
        _G.__ark_ac_wave_score_hook_err = tostring(err_ws_hook)
      end
    end
  end
end

local function __ac_apply_to_actdata(vdata, gdata)
  local cfg = __ac_ov_cfg
  if type(cfg) ~= 'table' or vdata == nil then
    __ark_autochess_override_result = {{ ok = false, err = 'vdata_or_cfg_nil' }}
    return
  end
  local ok_res, res = pcall(function()
    local applied = {{ effect_buffs = 0, garrisons = 0, garrison_defs = 0, char_chess_garrisons = 0, char_chess_bonds = 0, char_chess_descs = 0, diy_char_bonds = 0, bonds = 0, bands = 0, effect_infos = 0, effect_desc_params = 0, custom_diff_effects = 0, wave_score_counts = 0, boss_bloods = 0, wave_score_hook = __ac_wave_score_hook_active }}
    if type(cfg.effect_buffs) == 'table' and vdata.effectBuffInfoDataDict ~= nil then
      for eff_id, kv in pairs(cfg.effect_buffs) do
        local ok_e, buff_list = vdata.effectBuffInfoDataDict:TryGetValue(eff_id)
        if ok_e and buff_list ~= nil then
          local cnt = buff_list.Count
          for idx = 0, cnt - 1 do
            local bi = buff_list[idx]
            if bi ~= nil and bi.blackboard ~= nil then
              local flat = {{}}
              for k, v in pairs(kv) do
                local prefix, real_k = string.match(k, '^(%d+):(.+)$')
                if prefix ~= nil then
                  if tonumber(prefix) == idx then flat[real_k] = v end
                else
                  flat[k] = v
                end
              end
              applied.effect_buffs = applied.effect_buffs + __ac_apply_bb(bi.blackboard, flat)
            end
          end
        end
      end
    end

    if type(cfg.garrison_blackboards) == 'table' and vdata.garrisonDataDict ~= nil then
      for gid, kv in pairs(cfg.garrison_blackboards) do
        local ok_g, gdata = vdata.garrisonDataDict:TryGetValue(gid)
        if ok_g and gdata ~= nil and gdata.blackboard ~= nil then
          applied.garrisons = applied.garrisons + __ac_apply_bb(gdata.blackboard, kv)
        end
      end
    end

    if type(cfg.garrison_defs) == 'table' and vdata.garrisonDataDict ~= nil then
      local g_cls = CS.Torappu.ActAutoChessData.ActAutoChessGarrisonData
      for gid, defn in pairs(cfg.garrison_defs) do
        if type(defn) == 'table' then
          local ok_exist, gdata = vdata.garrisonDataDict:TryGetValue(gid)
          if not ok_exist or gdata == nil then
            gdata = g_cls()
          end
          if defn.garrisonDesc ~= nil then gdata.garrisonDesc = tostring(defn.garrisonDesc) end
          if defn.description ~= nil then gdata.description = tostring(defn.description) end
          if defn.eventType ~= nil then gdata.eventType = tostring(defn.eventType) end
          if defn.eventTypeDesc ~= nil then gdata.eventTypeDesc = tostring(defn.eventTypeDesc) end
          if defn.eventTypeIcon ~= nil then gdata.eventTypeIcon = tostring(defn.eventTypeIcon) end
          if defn.eventTypeSmallIcon ~= nil then gdata.eventTypeSmallIcon = tostring(defn.eventTypeSmallIcon) end
          if defn.effectType ~= nil then gdata.effectType = tostring(defn.effectType) end
          if defn.charLevel ~= nil then gdata.charLevel = math.floor(tonumber(defn.charLevel) or 0) end
          if defn.battleRuneKey ~= nil and tostring(defn.battleRuneKey) ~= '' then
            gdata.battleRuneKey = tostring(defn.battleRuneKey)
          end
          if gdata.blackboard == nil then
            local ok_bb, bb_new = pcall(function() return CS.Torappu.Blackboard() end)
            if ok_bb and bb_new ~= nil then gdata.blackboard = bb_new end
          end
          if type(defn.blackboard) == 'table' and gdata.blackboard ~= nil then
            __ac_apply_bb(gdata.blackboard, defn.blackboard)
          end
          if ok_exist then
            pcall(function() vdata.garrisonDataDict:Remove(gid) end)
          end
          vdata.garrisonDataDict:Add(gid, gdata)
          applied.garrison_defs = applied.garrison_defs + 1
        end
      end
    end

    if type(cfg.char_chess_garrisons) == 'table' and vdata.charChessDataDict ~= nil then
      for cid, gids in pairs(cfg.char_chess_garrisons) do
        if type(gids) == 'table' then
          local ok_c, cdata = vdata.charChessDataDict:TryGetValue(cid)
          if ok_c and cdata ~= nil then
            if cdata.garrisonIds == nil then
              local ok_l, new_l = pcall(function() return CS.System.Collections.Generic.List(CS.System.String)() end)
              if ok_l and new_l ~= nil then cdata.garrisonIds = new_l end
            end
            if cdata.garrisonIds ~= nil then
              cdata.garrisonIds:Clear()
              for _, gid in ipairs(gids) do
                cdata.garrisonIds:Add(tostring(gid))
              end
              applied.char_chess_garrisons = applied.char_chess_garrisons + 1
            end
          end
        end
      end
    end

    if type(cfg.char_chess_bonds) == 'table' and vdata.charChessDataDict ~= nil then
      for cid, bids in pairs(cfg.char_chess_bonds) do
        if type(bids) == 'table' then
          local ok_c, cdata = vdata.charChessDataDict:TryGetValue(cid)
          if ok_c and cdata ~= nil then
            local old_set = {{}}
            if cdata.bondIds ~= nil then
              for bi = 0, cdata.bondIds.Count - 1 do
                old_set[tostring(cdata.bondIds[bi])] = true
              end
            else
              local ok_l, new_l = pcall(function() return CS.System.Collections.Generic.List(CS.System.String)() end)
              if ok_l and new_l ~= nil then cdata.bondIds = new_l end
            end
            if cdata.bondIds ~= nil then
              local new_set = {{}}
              cdata.bondIds:Clear()
              for _, bid in ipairs(bids) do
                local bs = tostring(bid)
                cdata.bondIds:Add(bs)
                new_set[bs] = true
              end
              applied.char_chess_bonds = applied.char_chess_bonds + 1
              if vdata.bondInfoDict ~= nil then
                for bs, _ in pairs(new_set) do
                  if not old_set[bs] then
                    local ok_b, bdata = vdata.bondInfoDict:TryGetValue(bs)
                    if ok_b and bdata ~= nil and bdata.chessIdList ~= nil then
                      local found = false
                      for ci = 0, bdata.chessIdList.Count - 1 do
                        if tostring(bdata.chessIdList[ci]) == cid then found = true; break end
                      end
                      if not found then bdata.chessIdList:Add(cid) end
                    end
                  end
                end
                for bs, _ in pairs(old_set) do
                  if not new_set[bs] then
                    local ok_b, bdata = vdata.bondInfoDict:TryGetValue(bs)
                    if ok_b and bdata ~= nil and bdata.chessIdList ~= nil then
                      pcall(function() bdata.chessIdList:Remove(cid) end)
                    end
                  end
                end
              end
            end
          end
        end
      end
    end

    if type(cfg.char_chess_descs) == 'table' and vdata.charChessDataDict ~= nil then
      for cid, dtext in pairs(cfg.char_chess_descs) do
        local ok_c, cdata = vdata.charChessDataDict:TryGetValue(cid)
        if ok_c and cdata ~= nil and dtext ~= nil then
          cdata.desc = tostring(dtext)
          applied.char_chess_descs = applied.char_chess_descs + 1
        end
      end
    end

    if type(cfg.diy_char_bonds) == 'table' and vdata.diyChessInfoDict ~= nil then
      for char_id, bids in pairs(cfg.diy_char_bonds) do
        if type(bids) == 'table' then
          local ok_exist, blist = vdata.diyChessInfoDict:TryGetValue(char_id)
          if not ok_exist or blist == nil then
            local ok_l, new_l = pcall(function() return CS.System.Collections.Generic.List(CS.System.String)() end)
            if ok_l and new_l ~= nil then
              blist = new_l
              if ok_exist then pcall(function() vdata.diyChessInfoDict:Remove(char_id) end) end
              vdata.diyChessInfoDict:Add(char_id, blist)
            end
          end
          if blist ~= nil then
            blist:Clear()
            for _, bid in ipairs(bids) do
              blist:Add(tostring(bid))
            end
            applied.diy_char_bonds = applied.diy_char_bonds + 1
          end
        end
      end
    end

    if type(cfg.char_chess_upgrade_num) == 'table' and vdata.charChessDataDict ~= nil then
      for cid, num in pairs(cfg.char_chess_upgrade_num) do
        local ok_c, cdata = vdata.charChessDataDict:TryGetValue(cid)
        if ok_c and cdata ~= nil and tonumber(num) ~= nil then
          cdata.upgradeNum = tonumber(num)
        end
      end
    end

    if type(cfg.bond_overrides) == 'table' and vdata.bondInfoDict ~= nil then
      for bid, kv in pairs(cfg.bond_overrides) do
        local ok_b, bdata = vdata.bondInfoDict:TryGetValue(bid)
        if ok_b and bdata ~= nil then
          if kv.activeCount ~= nil then
            bdata.activeCount = kv.activeCount
            if bdata.activeParamList ~= nil and bdata.activeParamList.Count >= 1 then
              pcall(function() bdata.activeParamList[0] = tostring(kv.activeCount) end)
            end
            applied.bonds = applied.bonds + 1
          end
          if kv.activeParam1 ~= nil and bdata.activeParamList ~= nil and bdata.activeParamList.Count >= 2 then
            pcall(function() bdata.activeParamList[1] = tostring(kv.activeParam1) end)
            applied.bonds = applied.bonds + 1
          end
          if kv.maxLayer ~= nil then bdata.maxLayer = kv.maxLayer; applied.bonds = applied.bonds + 1 end
          if kv.maxInactiveBondCount ~= nil then bdata.maxInactiveBondCount = kv.maxInactiveBondCount; applied.bonds = applied.bonds + 1 end
          if kv.noStack ~= nil then bdata.noStack = kv.noStack; applied.bonds = applied.bonds + 1 end
          if kv.name ~= nil then bdata.name = tostring(kv.name); applied.bonds = applied.bonds + 1 end
          if kv.desc ~= nil then bdata.desc = tostring(kv.desc); applied.bonds = applied.bonds + 1 end
          if kv.descAppend ~= nil then
            local cur = tostring(bdata.desc or '')
            local suf = tostring(kv.descAppend)
            if string.find(cur, suf, 1, true) == nil then
              bdata.desc = cur .. suf
              applied.bonds = applied.bonds + 1
            end
          end
        end
      end
    end

    if type(cfg.effect_info_overrides) == 'table' and vdata.effectInfoDataDict ~= nil then
      for eid, kv in pairs(cfg.effect_info_overrides) do
        local ok_ei, eidata = vdata.effectInfoDataDict:TryGetValue(eid)
        if ok_ei and eidata ~= nil then
          if kv.effectName ~= nil then eidata.effectName = tostring(kv.effectName); applied.effect_infos = applied.effect_infos + 1 end
          if kv.effectDesc ~= nil then eidata.effectDesc = tostring(kv.effectDesc); applied.effect_infos = applied.effect_infos + 1 end
          if kv.effectDescAppend ~= nil then
            local cur = tostring(eidata.effectDesc or '')
            local suf = tostring(kv.effectDescAppend)
            if string.find(cur, suf, 1, true) == nil then
              eidata.effectDesc = cur .. suf
              applied.effect_infos = applied.effect_infos + 1
            end
          end
        end
      end
    end

    if type(cfg.effect_desc_param_overrides) == 'table' and vdata.effectDescParamDataDict ~= nil then
      for eid, kv in pairs(cfg.effect_desc_param_overrides) do
        local ok_ep, epdata = vdata.effectDescParamDataDict:TryGetValue(eid)
        if ok_ep and epdata ~= nil then
          if type(kv.bondPhaseCountList) == 'table' and epdata.bondPhaseCountList ~= nil then
            epdata.bondPhaseCountList:Clear()
            for _, v in ipairs(kv.bondPhaseCountList) do
              epdata.bondPhaseCountList:Add(math.floor(tonumber(v) or 0))
            end
            applied.effect_desc_params = applied.effect_desc_params + 1
          end
        end
      end
    end

    if type(cfg.band_overrides) == 'table' and vdata.bandDataListDict ~= nil then
      for band_id, kv in pairs(cfg.band_overrides) do
        local ok_bd, bd = vdata.bandDataListDict:TryGetValue(band_id)
        if ok_bd and bd ~= nil then
          if kv.totalHp ~= nil then bd.totalHp = kv.totalHp; applied.bands = applied.bands + 1 end
          if kv.effectId ~= nil then bd.effectId = tostring(kv.effectId); applied.bands = applied.bands + 1 end
        end
      end
    end

    if type(cfg.custom_enemy_difficulty_effects) == 'table' and vdata.effectInfoDataDict ~= nil and vdata.effectBuffInfoDataDict ~= nil then
      local ok_ti, tmpl_info = vdata.effectInfoDataDict:TryGetValue('aceffect_enemy_6')
      local ok_b6, tmpl_b6 = vdata.effectBuffInfoDataDict:TryGetValue('aceffect_enemy_6')
      local ok_b1, tmpl_b1 = vdata.effectBuffInfoDataDict:TryGetValue('aceffect_enemy_1')
      local tmpl_mul, tmpl_add, tmpl_mspd = nil, nil, nil
      if ok_b6 and tmpl_b6 ~= nil then
        for idx = 0, tmpl_b6.Count - 1 do
          local bi = tmpl_b6[idx]
          if bi ~= nil then
            if bi.key == 'enemy_attribute_mul' and tmpl_mul == nil then tmpl_mul = bi end
            if bi.key == 'enemy_attribute_add' and tmpl_add == nil then tmpl_add = bi end
          end
        end
      end
      if ok_b1 and tmpl_b1 ~= nil then
        for idx = 0, tmpl_b1.Count - 1 do
          local bi = tmpl_b1[idx]
          if bi ~= nil and bi.key == 'env_gbuff_new' and tmpl_mspd == nil then
            tmpl_mspd = bi
          end
        end
      end
      local info_cls = CS.Torappu.ActAutoChessData.ActAutoChessEffectInfoData
      local buff_cls = CS.Torappu.ActAutoChessData.ActAutoChessBuffInfoData
      local list_cls = CS.System.Collections.Generic.List(buff_cls)
      for eid, spec in pairs(cfg.custom_enemy_difficulty_effects) do
        if type(spec) == 'table' then
          local hp = tonumber(spec.hp) or 1.0
          local atk = tonumber(spec.atk) or 1.0
          local aspd = tonumber(spec.aspd) or 0.0
          local mspd = tonumber(spec.mspd) or 0.0

          local eidata = info_cls()
          eidata.effectId = tostring(eid)
          if ok_ti and tmpl_info ~= nil then
            eidata.effectType = tmpl_info.effectType
          end
          eidata.continuedRound = -1
          eidata.displayInHUD = false
          eidata.effectName = '自定义波次难度 R' .. tostring(spec.round or '')
          eidata.effectDesc = string.format(
            '所有敌人最大生命值×%.2f，攻击力×%.2f，攻速%+.0f，移速%+.0f%%',
            hp, atk, aspd, mspd * 100.0
          )
          if vdata.effectInfoDataDict:ContainsKey(eid) then
            pcall(function() vdata.effectInfoDataDict:Remove(eid) end)
          end
          vdata.effectInfoDataDict:Add(eid, eidata)

          local blist = list_cls()
          if (math.abs(hp - 1.0) > 1e-6 or math.abs(atk - 1.0) > 1e-6) and tmpl_mul ~= nil then
            local bi = buff_cls()
            bi.key = tmpl_mul.key
            local bb = __ac_clone_bb(tmpl_mul.blackboard)
            bb:Assign('max_hp', hp)
            bb:Assign('atk', atk)
            bi.blackboard = bb
            blist:Add(bi)
          end
          if math.abs(aspd) > 1e-6 and tmpl_add ~= nil then
            local bi = buff_cls()
            bi.key = tmpl_add.key
            local bb = __ac_clone_bb(tmpl_add.blackboard)
            bb:Assign('attack_speed', aspd)
            bi.blackboard = bb
            blist:Add(bi)
          end
          if math.abs(mspd) > 1e-6 and tmpl_mspd ~= nil then
            local bi = buff_cls()
            bi.key = tmpl_mspd.key
            local bb = __ac_clone_bb(tmpl_mspd.blackboard)
            bb:Assign('move_speed', mspd)
            bi.blackboard = bb
            blist:Add(bi)
          end
          if vdata.effectBuffInfoDataDict:ContainsKey(eid) then
            pcall(function() vdata.effectBuffInfoDataDict:Remove(eid) end)
          end
          vdata.effectBuffInfoDataDict:Add(eid, blist)
          applied.custom_diff_effects = applied.custom_diff_effects + 1
        end
      end
    end

    if type(cfg.wave_score_overrides) == 'table' and gdata ~= nil and gdata.constData ~= nil then
      local ws = cfg.wave_score_overrides
      if ws.min_count ~= nil and tonumber(ws.min_count) ~= nil then
        gdata.constData.minReplacedEnemyCount = math.floor(tonumber(ws.min_count))
        applied.wave_score_counts = applied.wave_score_counts + 1
      end
      if ws.max_count ~= nil and tonumber(ws.max_count) ~= nil then
        gdata.constData.maxReplacedEnemyCount = math.floor(tonumber(ws.max_count))
        applied.wave_score_counts = applied.wave_score_counts + 1
      end
    end

    if type(cfg.boss_blood_overrides) == 'table' and vdata.bossInfoDict ~= nil then
      for bid, spec in pairs(cfg.boss_blood_overrides) do
        local ok_bs, bentry = vdata.bossInfoDict:TryGetValue(bid)
        if ok_bs and bentry ~= nil and bentry.bloodDataDict ~= nil then
          if type(spec) == 'number' then
            local hp_v = math.max(1, math.floor(spec))
            pcall(function()
              local keys = {{}}
              local en = bentry.bloodDataDict.Keys:GetEnumerator()
              while en:MoveNext() do keys[#keys + 1] = en.Current end
              for _, mk in ipairs(keys) do
                bentry.bloodDataDict[mk] = hp_v
                applied.boss_bloods = applied.boss_bloods + 1
              end
            end)
          elseif type(spec) == 'table' then
            for mk, hp_raw in pairs(spec) do
              if tonumber(hp_raw) ~= nil then
                bentry.bloodDataDict[tostring(mk)] = math.max(1, math.floor(tonumber(hp_raw)))
                applied.boss_bloods = applied.boss_bloods + 1
              end
            end
          end
        end
      end
    end

    return {{ ok = true, applied = applied }}
  end)
  if ok_res then
    __ark_autochess_override_result = res
  else
    __ark_autochess_override_result = {{ ok = false, err = tostring(res) }}
  end
end

local __ac_dc_cls = CS.Torappu.Battle.DataCenter.AutoChessDataCenter
local __ac_ok_dc, __ac_dc = pcall(function() return __ac_dc_cls.instanceOrNull end)
if __ac_ok_dc and __ac_dc ~= nil and __ac_dc.actData ~= nil then
  __ac_apply_to_actdata(__ac_dc.actData, __ac_dc.gameData)
else
  local __ac_util = require('xlua.util')
  __ac_util.hotfix_ex(__ac_dc_cls, 'Start', function(self, activityId)
    self:Start(activityId)
    __ac_apply_to_actdata(self.actData, self.gameData)
  end)
  __ark_autochess_override_result = {{ ok = true, pending = true, wave_score_hook = __ac_wave_score_hook_active }}
end
"""


# ---------------------------------------------------------------------------
# Resource planning & BattleSpec builder
# ---------------------------------------------------------------------------


def collect_mode_wave_levels(
    catalog: AutoChessCatalog,
    mode_id: str,
    *,
    boss_id: str | None = None,
    hidden_boss_id: str | None = None,
) -> list[str]:
    """Collect every wave level path needed for a full Solo AutoChess run in ``mode_id``."""
    levels: list[str] = []
    seen: set[str] = set()

    def _add(lid: str | None) -> None:
        if not lid:
            return
        norm = str(lid).strip()
        if norm and norm not in seen:
            seen.add(norm)
            levels.append(norm)

    mode_rounds = catalog.battle_data.get(mode_id) or {}
    for r_num in sorted(mode_rounds.keys()):
        entries = mode_rounds[r_num]
        has_boss = any(e.boss_id is not None for e in entries)
        if has_boss:
            for e in entries:
                if (boss_id and e.boss_id == boss_id) or (hidden_boss_id and e.boss_id == hidden_boss_id):
                    _add(e.level_id)
            if not any((boss_id and e.boss_id == boss_id) or (hidden_boss_id and e.boss_id == hidden_boss_id) for e in entries):
                _add(entries[0].level_id)
        else:
            for e in entries:
                _add(e.level_id)

    _add(catalog.const_data.escaped_single_level_id)
    _add(catalog.const_data.escaped_multi_level_id)
    _add(catalog.const_data.enemy_data_level_id)
    return levels


_DERIVED_HIDDEN_PRELOAD_CHAR_IDS: frozenset[str] = frozenset(
    {
        "char_616_pithst",
        "char_618_acrbot",
    }
)


def collect_shop_preload_operators(
    catalog: AutoChessCatalog,
    mode_id: str,
    *,
    max_tier: int = 6,
    limit: int | None = None,
    active_bonds: Collection[str] | None = None,
    squad_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    diy_selections: Any = None,
) -> list[dict[str, Any]]:
    """Build operator preload entries for unbanned shop pool, selected DIY ops & hidden derived chars."""
    eff_active_bonds = (
        set(active_bonds)
        if active_bonds is not None
        else set(catalog.get_mode_active_bonds(mode_id))
    )
    sq_ov = squad_overrides or {}
    ops: list[dict[str, Any]] = []
    seen_chars: set[str] = set()

    for cid, cshop in sorted(catalog.char_shop_chesses.items(), key=lambda kv: (kv[1].chess_level, kv[0])):
        is_derived_hidden = cshop.char_id in _DERIVED_HIDDEN_PRELOAD_CHAR_IDS
        if cshop.is_hidden and not is_derived_hidden:
            continue
        if not is_derived_hidden and cshop.chess_level > max_tier:
            continue
        if not is_derived_hidden and catalog.is_char_banned_by_bonds(cid, eff_active_bonds):
            continue
        eff_char_id = cshop.tmpl_id or cshop.char_id
        if not eff_char_id or eff_char_id in seen_chars:
            continue
        seen_chars.add(eff_char_id)
        ov = sq_ov.get(cid) or sq_ov.get(eff_char_id) or sq_ov.get(cshop.char_id) or {}
        skill_idx = max(0, int(ov.get("skill_index", cshop.default_skill_index)))
        equip_id = str(
            ov.get("current_equip")
            if "current_equip" in ov
            else (cshop.default_uni_equip_id or "")
        )
        entry: dict[str, Any] = {
            "id": eff_char_id,
            "skill_index": skill_idx,
        }
        if cshop.tmpl_id:
            entry["template_id"] = cshop.tmpl_id
        if equip_id:
            entry["module"] = {"id": equip_id, "level": 3}
        if ov.get("skin_id"):
            entry["skin_id"] = str(ov["skin_id"])
        ops.append(entry)
        if limit is not None and len(ops) >= limit:
            break

    # Preload selected DIY operators (5-tier / 6-tier) so Spine/skill/module ABs are staged!
    flat_diy: list[Mapping[str, Any]] = []
    if isinstance(diy_selections, Mapping):
        for lst in diy_selections.values():
            if isinstance(lst, Sequence) and not isinstance(lst, (str, bytes)):
                flat_diy.extend(e for e in lst if isinstance(e, Mapping))
    elif isinstance(diy_selections, Sequence) and not isinstance(diy_selections, (str, bytes)):
        flat_diy.extend(e for e in diy_selections if isinstance(e, Mapping))

    for d in flat_diy:
        if limit is not None and len(ops) >= limit:
            break
        dcid = str(d.get("char_id") or "").strip()
        if not dcid or dcid in seen_chars:
            continue
        seen_chars.add(dcid)
        entry = {
            "id": dcid,
            "skill_index": max(0, int(d.get("skill_index", 0) or 0)),
        }
        deq = str(d.get("current_equip") or "").strip()
        if deq:
            entry["module"] = {"id": deq, "level": 3}
        if d.get("skin_id"):
            entry["skin_id"] = str(d["skin_id"])
        ops.append(entry)

    # Defensive fallback: guarantee hidden derived operators are preloaded even if absent from char_shop_chesses
    if limit is None or len(ops) < limit:
        for hid in sorted(_DERIVED_HIDDEN_PRELOAD_CHAR_IDS):
            if hid in seen_chars:
                continue
            seen_chars.add(hid)
            ops.append({"id": hid, "skill_index": 0})
            if limit is not None and len(ops) >= limit:
                break
    return ops


def collect_shop_preload_traps(catalog: AutoChessCatalog) -> list[str]:
    """Collect distinct trap prefab keys referenced by AutoChess equips/traps."""
    traps: list[str] = []
    seen: set[str] = set()
    for tspec in catalog.trap_chesses.values():
        if tspec.char_id and tspec.char_id not in seen:
            seen.add(tspec.char_id)
            traps.append(tspec.char_id)
    return traps


def build_sandbox_client_overrides(catalog: AutoChessCatalog) -> dict[str, Any]:
    """Derive Unity client ActivityDB patches from active SandboxOverrides.

    Covers:
      - ``remove_bond_layer_cap``: lifts per-battle/per-round ``max_add_count_per_battle`` /
        ``max_add`` caps on all in-battle ``ADD_BOND`` garrisons (75+ garrisons) and any
        positive ``BondInfo.maxLayer``.
      - ``bond_threshold_delta``: shifts ``BondInfo.activeCount`` & ``activeParamList``
        (including ``activeParamList[1]`` for ``count_threshold_downward`` bonds).
      - ``char_merge_count``: updates ``CharChessData.upgradeNum`` (2..6) for merge UI.
      - ``bonus_hp``: updates ``BandData.totalHp`` so Unity HUD matches server HP.

    Note: ``bond_layer_multiplier`` is applied authoritatively in ``bonds.py:add_bond_layer``
    (single source of truth) and MUST NOT also multiply in-battle ``bond_add_count``.
    """
    sb = catalog.balance.sandbox
    if not sb.enabled:
        return {}
    out: dict[str, Any] = {}
    bond_ov: dict[str, dict[str, Any]] = {}
    garrison_bb: dict[str, dict[str, Any]] = {}

    if sb.remove_bond_layer_cap:
        for bid, bspec in catalog.bonds.items():
            if bspec.max_layer > 0 and not bspec.no_stack:
                bond_ov.setdefault(bid, {})["maxLayer"] = 32767
        for gid, gspec in catalog.garrisons.items():
            if gspec.event_type != "IN_BATTLE" or gspec.effect_type != "ADD_BOND":
                continue
            for cap_key in ("max_add_count_per_battle", "max_add"):
                if cap_key in gspec.blackboard and float(gspec.blackboard[cap_key]) > 0:
                    garrison_bb.setdefault(gid, {})[cap_key] = 9999.0

    if sb.bond_threshold_delta != 0:
        delta = int(sb.bond_threshold_delta)
        for bid, bspec in catalog.bonds.items():
            if bspec.active_condition_template == "count_threshold_downward":
                low = int(bspec.active_param_list[0]) if len(bspec.active_param_list) >= 1 else bspec.active_count
                high = int(bspec.active_param_list[1]) if len(bspec.active_param_list) >= 2 else (low + 1)
                entry = bond_ov.setdefault(bid, {})
                entry["activeCount"] = max(1, low + delta)
                if len(bspec.active_param_list) >= 2:
                    entry["activeParam1"] = max(2, high + delta)
            elif bspec.active_count > 0:
                bond_ov.setdefault(bid, {})["activeCount"] = max(1, bspec.active_count + delta)

    if sb.bonus_hp != 0:
        band_ov: dict[str, dict[str, Any]] = {}
        for bid, bspec in catalog.bands.items():
            band_ov[bid] = {"totalHp": max(1, bspec.total_hp + int(sb.bonus_hp))}
        if band_ov:
            out["band_overrides"] = band_ov

    if bond_ov:
        out["bond_overrides"] = bond_ov
    if garrison_bb:
        out["garrison_blackboards"] = garrison_bb
    if sb.char_merge_count is not None:
        upg_map: dict[str, int] = {}
        target_merge = max(2, min(6, int(sb.char_merge_count)))
        for cid, cspec in catalog.char_chesses.items():
            if not cspec.is_golden and cspec.upgrade_num > 0:
                if target_merge != cspec.upgrade_num:
                    upg_map[cid] = target_merge
        if upg_map:
            out["char_chess_upgrade_num"] = upg_map

    if sb.round_difficulty_curve:
        custom_diff: dict[str, dict[str, Any]] = {}
        for r_num, entry in sorted(sb.round_difficulty_curve.items()):
            custom_diff[f"aceffect_custom_diff_r{r_num}"] = {
                "round": int(r_num),
                "hp": float(entry.get("hp", 1.0)),
                "atk": float(entry.get("atk", 1.0)),
                "aspd": float(entry.get("aspd", 0.0)),
                "mspd": float(entry.get("mspd", 0.0)),
            }
        if custom_diff:
            out["custom_enemy_difficulty_effects"] = custom_diff

    if (
        sb.round_wave_scores
        or sb.wave_score_scale != 1.0
        or sb.round_wave_score_scales
        or sb.min_replaced_enemy_count is not None
        or sb.max_replaced_enemy_count is not None
    ):
        out["wave_score_overrides"] = {
            "round_scores": {
                str(k): float(v) for k, v in sorted(sb.round_wave_scores.items())
            },
            "global_scale": float(sb.wave_score_scale),
            "round_scales": {
                str(k): float(v) for k, v in sorted(sb.round_wave_score_scales.items())
            },
            "min_count": sb.min_replaced_enemy_count,
            "max_count": sb.max_replaced_enemy_count,
        }
    return out


def build_autochess_battle_spec(
    catalog: AutoChessCatalog,
    server_address: str,
    config: AutoChessServerConfig,
    *,
    stage_id: str,
    boss_id: str | None = None,
    hidden_boss_id: str | None = None,
    active_bonds: Collection[str] | None = None,
    preload_all_shop_operators: bool = True,
    preload_operator_limit: int | None = None,
    preload_traps: bool = True,
    client_overrides: Mapping[str, Any] | None = None,
    custom_manifest_path: str | Path | None = None,
    assembled: AssembledLaunch | None = None,
    player_diy_slots: Mapping[str, Any] | None = None,
    enable_multi_player: bool | None = None,
    player_uid: str | None = None,
    extra_pre_lua: str = "",
) -> BattleSpec:
    """Create a ``BattleSpec`` configured for direct-boot AutoChess against ``server_address``."""
    stage_spec = catalog.stages.get(stage_id)
    if stage_spec is None:
        raise ValueError(f"Unknown AutoChess stage_id: {stage_id}")

    wave_levels = collect_mode_wave_levels(
        catalog,
        config.mode_id,
        boss_id=boss_id,
        hidden_boss_id=hidden_boss_id,
    )
    trap_keys = collect_shop_preload_traps(catalog) if preload_traps else []
    operators = (
        collect_shop_preload_operators(
            catalog,
            config.mode_id,
            limit=preload_operator_limit,
            active_bonds=active_bonds,
            squad_overrides=config.squad_overrides,
            diy_selections=config.diy_selections,
        )
        if preload_all_shop_operators
        else []
    )

    merged_client_overrides: dict[str, Any] = {}
    if catalog.default_client_overrides:
        merged_client_overrides = _deep_merge(merged_client_overrides, catalog.default_client_overrides)
    sb_client_ov = build_sandbox_client_overrides(catalog)
    if sb_client_ov:
        merged_client_overrides = _deep_merge(merged_client_overrides, sb_client_ov)
    if assembled is not None and assembled.autochess_client_overrides:
        merged_client_overrides = _deep_merge(merged_client_overrides, assembled.autochess_client_overrides)
    if client_overrides:
        merged_client_overrides = _deep_merge(merged_client_overrides, client_overrides)

    # Resolve per-player DIY slots into concrete `char_chess_garrisons` / `char_chess_bonds`
    # so Unity displays custom garrisons & bonds on whichever chess_char_{5|6}_diy{1|2}_{a|b} slot is assigned.
    diy_char_garrisons = merged_client_overrides.get("diy_char_garrisons")
    if player_diy_slots:
        ch_garrisons = dict(merged_client_overrides.get("char_chess_garrisons") or {})
        ch_bonds = dict(merged_client_overrides.get("char_chess_bonds") or {})
        for slot_cid, diy_cfg in player_diy_slots.items():
            cid_char = getattr(diy_cfg, "char_id", "")
            g_norm = list(getattr(diy_cfg, "garrison_ids", ()) or ())
            g_gold = list(getattr(diy_cfg, "golden_garrison_ids", ()) or ())
            if not g_norm and isinstance(diy_char_garrisons, Mapping) and cid_char in diy_char_garrisons:
                entry = diy_char_garrisons[cid_char]
                if isinstance(entry, Mapping):
                    g_norm = [str(x) for x in (entry.get("garrison_ids") or ()) if str(x).strip()]
                    g_gold = [str(x) for x in (entry.get("golden_garrison_ids") or ()) if str(x).strip()] or g_norm
            gold_cid = catalog.resolve_golden_chess_id(slot_cid)
            if g_norm:
                ch_garrisons[slot_cid] = g_norm
                if gold_cid:
                    ch_garrisons[gold_cid] = g_gold or g_norm
            b_ids = list(getattr(diy_cfg, "bond_ids", ()) or ())
            if b_ids:
                ch_bonds[slot_cid] = b_ids
                if gold_cid:
                    ch_bonds[gold_cid] = b_ids
        if ch_garrisons:
            merged_client_overrides["char_chess_garrisons"] = ch_garrisons
        if ch_bonds:
            merged_client_overrides["char_chess_bonds"] = ch_bonds

    pre_lua_parts: list[str] = []
    if merged_client_overrides:
        pre_lua_parts.append(build_client_override_lua(merged_client_overrides))
    if extra_pre_lua:
        pre_lua_parts.append(extra_pre_lua)

    eff_multi = (
        bool(enable_multi_player)
        if enable_multi_player is not None
        else (
            len(config.player_uids or ()) > 1
            or str(config.mode_id or "").startswith("mode_multi_")
        )
    )
    eff_player_uid = str(player_uid or config.player_uid)

    spec = BattleSpec(
        stage=stage_spec.level_id,
        mode="AUTOCHESS",
        game_tag="autochess",
        stage_type="ACTIVITY",
        operators=operators,
        custom_manifest_path=custom_manifest_path,
        autochess={
            "activity_id": "act3autochess",
            "version_id": catalog.client_version_id,
            "mode_id": config.mode_id,
            "scene_id": config.scene_id,
            "server_address": server_address,
            "server_token": config.server_token,
            "player_uid": eff_player_uid,
            "skin_id": config.skin_id,
            "enable_multi_player": eff_multi,
            "sync_timestamp": config.sync_timestamp,
            "preload_waves": wave_levels,
            "preload_traps": trap_keys,
            "preload_enemies": list(catalog.dynamic_enemy_keys),
        },
        pre_lua="\n".join(pre_lua_parts),
        seed=config.seed,
        skip_avg=True,
    )
    if assembled is not None:
        spec = assembled.apply_to_battle_spec(spec)
    return spec


# ---------------------------------------------------------------------------
# High-level AutoChess Session (Server + Live ArkStudioPlayer)
# ---------------------------------------------------------------------------


@dataclass
class AutoChessLaunchResult:
    server: AutoChessServerThread
    battle: BattleSession
    spec: BattleSpec


class AutoChessSession:
    """Context manager launching both the local AutoChess TCP server and ArkStudioPlayer."""

    def __init__(
        self,
        catalog: AutoChessCatalog,
        server: AutoChessServerThread,
        battle: BattleSession,
        spec: BattleSpec,
    ) -> None:
        self.catalog = catalog
        self.server = server
        self.battle = battle
        self.spec = spec

    @property
    def controller(self):
        return self.server.controller

    @property
    def match(self):
        return self.server.controller.match

    @classmethod
    def start(
        cls,
        *,
        version_id: str | None = None,
        mode_id: str = "mode_single_funny",
        stage_id: str | None = "act3autochess_m01",
        band_id: str = "band_amiya",
        boss_id: str | None = None,
        hidden_boss_id: str | None = None,
        seed: int = 42,
        player_uid: str = "100001",
        nick_name: str = "Doctor",
        skin_id: str = "ac_n_initial",
        enemy_types: list[str] | None = None,
        balance_overrides: dict[str, Any] | None = None,
        rule_overrides: Sequence[EffectRuleOverride] = (),
        client_overrides: Mapping[str, Any] | None = None,
        squad_overrides: dict[str, dict[str, Any]] | None = None,
        banned_bond_ids: list[str] | None = None,
        diy_selections: list[dict[str, Any]] | dict[int, list[dict[str, Any]]] | None = None,
        default_potential_rank: int = 5,
        pack_ids: Sequence[str | Path] = (),
        ep_rules: Mapping[str, Any] | None = None,
        headless: bool = True,
        offscreen_gpu: bool = False,
        window_size: tuple[int, int] = (1280, 720),
        renderer: str = "vulkan",
        preload_all_shop_operators: bool = True,
        preload_operator_limit: int | None = None,
        preload_traps: bool = True,
        worker_slot: str | None = None,
        timeout: float = 180.0,
        activity_table_path: str | Path | None = None,
        extra_pre_lua: str = "",
        progress=lambda *a, **k: None,
    ) -> AutoChessSession:
        assembled: AssembledLaunch | None = None
        eff_balance = dict(balance_overrides) if balance_overrides else {}
        eff_rules = list(rule_overrides)
        eff_client = dict(client_overrides) if client_overrides else None
        eff_ep_rules = dict(ep_rules) if isinstance(ep_rules, Mapping) and ep_rules else None
        if pack_ids or eff_ep_rules:
            from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackResolutionError

            assembled = LaunchAssembler().assemble(
                AssemblyRequest(
                    mode="autochess",
                    pack_refs=list(pack_ids),
                    inline_ep_rules=eff_ep_rules,
                    inline_autochess_balance_overrides=eff_balance or None,
                    inline_autochess_client_overrides=eff_client,
                    inline_pre_lua=extra_pre_lua,
                )
            )
            if not assembled.ok:
                raise PackResolutionError("; ".join(assembled.error_messages), assembled.errors)
            eff_balance = assembled.autochess_balance_overrides
            eff_rules = [*assembled.autochess_rule_overrides, *eff_rules]
            eff_client = None  # already merged inside assembled.autochess_client_overrides
            extra_pre_lua = ""  # already merged inside assembled.extra_pre_lua

        catalog = AutoChessCatalog.load(
            activity_table_path=activity_table_path,
            balance_overrides=eff_balance or None,
            version_id=version_id,
        )
        if assembled is not None and assembled.autochess_catalog_overrides:
            catalog = catalog.with_overrides(assembled.autochess_catalog_overrides)
        srv_cfg = AutoChessServerConfig(
            version_id=catalog.version_id,
            mode_id=mode_id,
            stage_id=stage_id,
            band_id=band_id,
            boss_id=boss_id,
            hidden_boss_id=hidden_boss_id,
            seed=seed,
            player_uid=player_uid,
            nick_name=nick_name,
            skin_id=skin_id,
            enemy_types=enemy_types,
            balance_overrides=eff_balance or None,
            rule_overrides=eff_rules,
            squad_overrides=squad_overrides,
            banned_bond_ids=banned_bond_ids,
            diy_selections=diy_selections,
            default_potential_rank=default_potential_rank,
        )
        server = AutoChessServerThread(catalog, srv_cfg, host="127.0.0.1", port=0)
        address = server.start()
        try:
            p0 = server.controller.match.players.get(0)
            spec = build_autochess_battle_spec(
                catalog,
                address,
                srv_cfg,
                stage_id=server.controller.match.stage_id,
                boss_id=server.controller.match.boss_id,
                hidden_boss_id=server.controller.match.hidden_boss_id,
                active_bonds=server.controller.match.active_bond_ids,
                preload_all_shop_operators=preload_all_shop_operators,
                preload_operator_limit=preload_operator_limit,
                preload_traps=preload_traps,
                client_overrides=eff_client,
                assembled=assembled,
                player_diy_slots=p0.diy_slots if p0 is not None else None,
                extra_pre_lua=extra_pre_lua,
            )
            battle = BattleSession.start(
                spec=spec,
                headless=headless,
                offscreen_gpu=offscreen_gpu,
                window_size=window_size,
                renderer=renderer,
                pause_on_start=False,  # AutoChess requires live Update() to drive TCP Service + UI
                trace=True,
                ensure_lab=True,
                worker_slot=worker_slot,
                timeout=timeout,
                progress=progress,
            )
        except Exception:
            server.stop()
            raise
        return cls(catalog=catalog, server=server, battle=battle, spec=spec)

    def close(self) -> None:
        try:
            self.battle.close()
        finally:
            self.server.stop()

    def __enter__(self) -> AutoChessSession:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
