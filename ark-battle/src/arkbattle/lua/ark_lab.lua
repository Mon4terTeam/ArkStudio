
if __ark_lab == nil then
    __ark_lab = {
        version = 2,
        trace_enabled = false,
        trace_hooks_installed = false,
        trace_kinds = {
            damage = true,
            heal = true,
            ep_damage = true,
            ep_heal = true,
            sp = false,
            cancelled = true,
            skipped = true,
            hp_recovery = true,
            ep_break = true,
            buff = true,
            skill = true,
        },
        trace_seq = 0,
        trace_buf = {},
        trace_max = 6000,
        avg_skip_enabled = false,
        avg_hook_installed = false,
        god_uids = {},
        god_hook_installed = false,
        frame_rec_enabled = false,
        frame_rec_hook_installed = false,
        frame_rec_buf = {},
        frame_rec_max = 10000,
    }
else
    -- Ensure upgraded trace_kinds keys exist on hot-reload
    __ark_lab.version = 2
    if __ark_lab.frame_rec_buf == nil then __ark_lab.frame_rec_buf = {} end
    if __ark_lab.frame_rec_max == nil then __ark_lab.frame_rec_max = 10000 end
    local tk = __ark_lab.trace_kinds or {}
    local defaults = {
        damage = true, heal = true, ep_damage = true, ep_heal = true,
        sp = false, cancelled = true, skipped = true,
        hp_recovery = true, ep_break = true, buff = true, skill = true,
    }
    for k, v in pairs(defaults) do
        if tk[k] == nil then tk[k] = v end
    end
    __ark_lab.trace_kinds = tk
end

local lab = __ark_lab
local util = require('xlua.util')

pcall(function() xlua.private_accessible(CS.Torappu.Battle.Attributes) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Buff.BuffContainer) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Buff) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.GlobalBuff) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity.EPController) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity.ShieldUIController) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Character) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Enemy) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.BasicSkill) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.CastSkillWithLimitTimes) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.BattleController) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Deck) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Deck.Card) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.SelectorTrigger) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.TargetSelector) end)

-- === Minimal deterministic JSON encoder (Lua tables -> JSON) ===
local escape_map = {
    ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b',
    ['\f'] = '\\f', ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t',
}
local function escape_str(s)
    return '"' .. s:gsub('[%z\1-\31\\"]', function(c)
        return escape_map[c] or string.format('\\u%04x', c:byte())
    end) .. '"'
end

local function is_array(t)
    local max_i = 0
    local cnt = 0
    for k, _ in pairs(t) do
        if type(k) ~= 'number' or k < 1 or math.floor(k) ~= k then
            return false, 0
        end
        if k > max_i then max_i = k end
        cnt = cnt + 1
    end
    return max_i == cnt, max_i
end

function lab.json_encode(v, depth)
    depth = depth or 0
    if depth > 14 then return '"<max_depth>"' end
    local tv = type(v)
    if v == nil then return 'null' end
    if tv == 'boolean' then return v and 'true' or 'false' end
    if tv == 'number' then
        if v ~= v or v == math.huge or v == -math.huge then return 'null' end
        if math.floor(v) == v and math.abs(v) < 9007199254740992 then
            return string.format('%.0f', v)
        end
        return string.format('%.9g', v)
    end
    if tv == 'string' then return escape_str(v) end
    if tv == 'table' then
        local arr, n = is_array(v)
        if arr then
            local parts = {}
            for i = 1, n do
                parts[i] = lab.json_encode(v[i], depth + 1)
            end
            return '[' .. table.concat(parts, ',') .. ']'
        else
            local keys = {}
            for k, _ in pairs(v) do keys[#keys + 1] = k end
            table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
            local parts = {}
            for _, k in ipairs(keys) do
                parts[#parts + 1] = escape_str(tostring(k)) .. ':' .. lab.json_encode(v[k], depth + 1)
            end
            return '{' .. table.concat(parts, ',') .. '}'
        end
    end
    return escape_str(tostring(v))
end

-- === Numeric & Bit Helpers (Lua 5.1/LuaJIT + Lua 5.3/5.4 safe) ===
function lab.to_int(v)
    if v == nil then return 0 end
    if type(v) == 'number' then return v end
    local n = tonumber(tostring(v))
    return n or 0
end

function lab.enum_name(v)
    if v == nil then return nil end
    local s = tostring(v)
    local name = s:match("^([^:]+):")
    return name or s
end

local function bit_is_set(mask_num, bit_idx)
    if mask_num == nil or mask_num == 0 then return false end
    if bit_idx < 0 or bit_idx > 51 then return false end
    local p = 2 ^ bit_idx
    return (math.floor(mask_num / p) % 2) == 1
end

function lab.fp(val)
    if val == nil then return nil end
    if type(val) == 'number' then return val end
    local ok, f = pcall(function() return val:AsFloat() end)
    if ok and type(f) == 'number' then return f end
    return tonumber(tostring(val))
end

function lab.to_fp(num)
    return CS.Torappu.FP.FromFloat(tonumber(num) or 0)
end

function lab.frame()
    local ok, f = pcall(function() return CS.Torappu.Battle.BattleController.fixedFrameCnt end)
    return ok and f or 0
end

function lab.elapsed()
    local ok, t = pcall(function() return CS.Torappu.Battle.BattleController.userFixedPlayTime:AsFloat() end)
    return ok and t or 0.0
end

function lab.entity_summary(ent)
    if ent == nil then return nil end
    local ok, res = pcall(function()
        if ent:Equals(nil) then return nil end
        return {
            uid = ent.instanceUid,
            id = ent.id,
        }
    end)
    return ok and res or nil
end

function lab.resolve_host_summary(ent)
    if ent == nil then return nil end
    local ok, res = pcall(function()
        if ent:Equals(nil) then return nil end
        local cur = ent
        local root = nil
        for _ = 1, 4 do
            local ok_h, nxt = pcall(function() return cur:FetchHost() end)
            if not ok_h or nxt == nil then break end
            local is_nil = false
            pcall(function() is_nil = nxt:Equals(nil) end)
            if is_nil or nxt.instanceUid == cur.instanceUid then break end
            root = nxt
            cur = nxt
        end
        if root ~= nil then
            return { uid = root.instanceUid, id = root.id }
        end
        return nil
    end)
    return ok and res or nil
end

-- === Complete Enum Tables (verified against 2.8.01 dump.cs) ===
local ATTR_ENTRIES = {
    { 0,  "max_hp", "MAX_HP" },
    { 1,  "atk", "ATK" },
    { 2,  "def", "DEF" },
    { 3,  "magic_resistance", "MAGIC_RESISTANCE" },
    { 4,  "cost", "COST" },
    { 5,  "block_cnt", "BLOCK_CNT" },
    { 6,  "move_speed", "MOVE_SPEED" },
    { 7,  "attack_speed", "ATTACK_SPEED" },
    { 8,  "base_attack_time", "BASE_ATTACK_TIME" },
    { 13, "hp_recovery_per_sec", "HP_RECOVERY_PER_SEC" },
    { 14, "sp_recovery_per_sec", "SP_RECOVERY_PER_SEC" },
    { 15, "ability_range_forward_extend", "ABILITY_RANGE_FORWARD_EXTEND" },
    { 16, "max_deploy_count", "MAX_DEPLOY_COUNT" },
    { 17, "def_penetrate", "DEF_PENETRATE" },
    { 18, "magic_resist_penetrate", "MAGIC_RESIST_PENETRATE" },
    { 19, "hp_recovery_per_sec_by_max_hp_ratio", "HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO" },
    { 20, "taunt_level", "TAUNT_LEVEL" },
    { 21, "respawn_time", "RESPAWN_TIME" },
    { 22, "max_deck_stack_cnt", "MAX_DECK_STACK_CNT" },
    { 23, "mass_level", "MASS_LEVEL" },
    { 24, "base_force_level", "BASE_FORCE_LEVEL" },
    { 25, "def_penetrate_fixed", "DEF_PENETRATE_FIXED" },
    { 26, "one_minus_status_resistance", "ONE_MINUS_STATUS_RESISTANCE" },
    { 27, "magic_resist_penetrate_fixed", "MAGIC_RESIST_PENETRATE_FIXED" },
    { 28, "max_ep", "MAX_EP" },
    { 29, "ep_recovery_per_sec", "EP_RECOVERY_PER_SEC" },
    { 30, "sp_recover_ratio", "SP_RECOVER_RATIO" },
    { 31, "ep_damage_resistance", "EP_DAMAGE_RESISTANCE" },
    { 32, "ep_resistance", "EP_RESISTANCE" },
    { 33, "damage_hitrate_physical", "DAMAGE_HITRATE_PHYSICAL" },
    { 34, "damage_hitrate_magical", "DAMAGE_HITRATE_MAGICAL" },
    { 35, "ep_break_recover_speed", "EP_BREAK_RECOVER_SPEED" },
    { 36, "slow_down", "SLOW_DOWN" },
    { 37, "block_radius_scale", "BLOCK_RADIUS_SCALE" },
}

local ATTR_BY_KEY = {}
local ATTR_BY_IDX = {}
for _, e in ipairs(ATTR_ENTRIES) do
    ATTR_BY_KEY[e[2]] = e
    ATTR_BY_KEY[e[3]] = e
    ATTR_BY_IDX[e[1]] = e
end

local ABNORMAL_FLAGS = {
    { 0, "STUNNED" }, { 1, "SP_RECOVER_STOPPED" }, { 2, "TARGET_FREE" },
    { 3, "BLOCK_FREE" }, { 4, "HIDDEN" }, { 5, "INVINCIBLE" },
    { 6, "UNDEADABLE" }, { 7, "HEAL_FREE" }, { 8, "UNBALANCE_IMMUNE" },
    { 9, "INVISIBLE" }, { 11, "DISARMED" }, { 12, "SILENCED" },
    { 13, "UNMOVABLE" }, { 15, "ALLY_TARGET_FREE" }, { 16, "FROZEN" },
    { 17, "CAMOUFLAGE" }, { 18, "FORCE_DISARMED" },
    { 19, "STUNNED_NO_AMPLIFY_DAMAGE" }, { 20, "DISABLE_COMBAT" },
    { 21, "ELEMENT_FREE_ALL" }, { 22, "UNMOVABLE_PRIVATE" },
    { 23, "COLD" }, { 24, "SKILL_NOT_ACTIVATABLE" }, { 25, "LEVITATE" },
    { 26, "DURANCE" }, { 27, "NOT_WITHDRAWABLE" }, { 28, "OUT_OF_GROUND" },
    { 29, "SP_MODIFY_STOPPED" }, { 30, "ANTI_STATUS_RESISTABLE" },
    { 31, "DISARMED_COMBAT" }, { 32, "TOWER_TARGET_FREE" },
    { 33, "FEARED" }, { 34, "SKILL_ACTIVABLE_IN_ABNORMAL" },
    { 35, "MOTION_TARGET_FREE" }, { 36, "FORCE_LEVITATE" },
    { 37, "BUFF_ADD_CAN_BE_CANCELED_IF_DEFENSE" },
    { 38, "DEFENSE_BUFF_ADD_IF_CANCELABLE_BUFF" },
    { 39, "PALSY" }, { 40, "PALSYING" }, { 41, "ATTRACTED" },
    { 42, "FEARED_PRIVATE" }, { 43, "DOZE" }, { 44, "TELEPORTED" },
    { 45, "GROUND_BOUND" },
}

local ABNORMAL_COMBOS = {
    { 0, "SLEEPING" }, { 1, "SHELTERING" }, { 2, "ISOLATE" }, { 3, "NIGHTMARE" },
}

local ELEMENT_TYPES = {
    { 1, "SANITY" }, { 2, "WATER" }, { 3, "FIRE" }, { 4, "DARK" }, { 5, "ANGER" },
}

local function decode_flag_mask(mask_num)
    if mask_num == nil or mask_num == 0 then return {} end
    local out = {}
    for _, f in ipairs(ABNORMAL_FLAGS) do
        if bit_is_set(mask_num, f[1]) then
            out[#out + 1] = f[2]
        end
    end
    return out
end

local function decode_combo_mask(mask_num)
    if mask_num == nil or mask_num == 0 then return {} end
    local out = {}
    for _, c in ipairs(ABNORMAL_COMBOS) do
        if bit_is_set(mask_num, c[1]) then
            out[#out + 1] = c[2]
        end
    end
    return out
end

function lab.find_unit(uid, id_or_prefix, side_filter)
    local bc = CS.Torappu.Battle.BattleController.instance
    if bc == nil then error("No active BattleController") end
    local um = bc.unitManager
    if um == nil then error("UnitManager unavailable") end

    local function scan(col, kind, require_alive)
        if col == nil then return nil end
        local n = col.count
        for i = 0, n - 1 do
            local u = col[i]
            if u ~= nil then
                local ok_flag = false
                if require_alive then
                    pcall(function() ok_flag = u.alive end)
                else
                    pcall(function() ok_flag = u.isAlive end)
                end
                if ok_flag then
                    if uid ~= nil then
                        if u.instanceUid == uid then return u, kind end
                    elseif id_or_prefix ~= nil and id_or_prefix ~= "" then
                        local u_id = tostring(u.id or "")
                        if u_id == id_or_prefix then
                            return u, kind
                        end
                    end
                end
            end
        end
        return nil
    end

    for _, req_alive in ipairs({ true, false }) do
        if side_filter ~= "enemy" then
            local u, k = scan(um.characters, "character", req_alive)
            if u ~= nil then return u, k end
        end
        if side_filter ~= "character" then
            local u, k = scan(um.enemies, "enemy", req_alive)
            if u ~= nil then return u, k end
        end
        local u, k = scan(um.allUnits, "unit", req_alive)
        if u ~= nil then return u, k end
    end
    error("Unit not found (uid=" .. tostring(uid) .. ", id=" .. tostring(id_or_prefix) .. ")")
end

function lab.read_blackboard(bb)
    if bb == nil then return {} end
    local out = {}
    pcall(function()
        local cnt = bb.Count
        for i = 0, cnt - 1 do
            local pair = bb[i]
            local k = pair.key
            if k ~= nil and k ~= "" then
                if pair.valueStr ~= nil and pair.valueStr ~= "" then
                    out[k] = pair.valueStr
                else
                    out[k] = pair.value
                end
            end
        end
    end)
    return out
end

-- === Single-source Buff reader (m_buffUidMap, avoiding ClearWithWhiteList index-0 stale bug) ===
function lab.read_buffs(unit, include_finished)
    local buffs = {}
    pcall(function()
        local container = unit.buffContainer
        if container == nil then return end
        local uid_map = container.m_buffUidMap
        if uid_map == nil then return end
        local iter = uid_map:GetEnumerator()
        while iter:MoveNext() do
            local kv = iter.Current
            local b = kv.Value
            if b ~= nil then
                local finished = false
                pcall(function() finished = b.isFinished end)
                if include_finished or not finished then
                    local src = lab.entity_summary(b.source)
                    local lt = lab.fp(b.lifeTime)
                    local rt = lab.fp(b.remainingTime)
                    local et = lab.fp(b.existingTime)
                    local sc = b.stackCnt or 1
                    local raw_vsc = 0
                    local max_vsc = -1
                    pcall(function() raw_vsc = b.validStackCnt end)
                    pcall(function() max_vsc = b.m_maxValidStackCnt end)
                    -- Static Wiki: Buff.m_maxValidStackCnt defaults to -1 (or 0 on non-stacked buffs);
                    -- effective stack is stackCnt when max_vsc <= 0 else min(stackCnt, max_vsc).
                    local eff_sc = (max_vsc ~= nil and max_vsc > 0) and math.min(sc, max_vsc) or sc

                    local attr_mask = lab.to_int(b.attributeMask)
                    local ab_flag_mask = lab.to_int(b.abnormalFlagMask)
                    local ab_imm_mask = lab.to_int(b.abnormalImmuneMask)
                    local ab_anti_mask = lab.to_int(b.abnormalAntiMask)
                    local ab_combo_mask = lab.to_int(b.abnormalComboMask)
                    local ab_combo_imm_mask = lab.to_int(b.abnormalComboImmuneMask)

                    -- Read Buff's own 4 FP[] modifier arrays (already post-ProcessFinalScaler)
                    local attr_mods = {}
                    if attr_mask ~= 0 then
                        pcall(function()
                            local adds = b.m_attributeAdditions
                            local muls = b.m_attributeMultipliers
                            local fadds = b.m_attributeFinalAdditions
                            local fscs = b.m_attributeFinalScalers
                            for _, e in ipairs(ATTR_ENTRIES) do
                                local idx = e[1]
                                if bit_is_set(attr_mask, idx) then
                                    local a_v = adds ~= nil and lab.fp(adds[idx]) or 0
                                    local m_v = muls ~= nil and lab.fp(muls[idx]) or 0
                                    local fa_v = fadds ~= nil and lab.fp(fadds[idx]) or 0
                                    local fs_v = fscs ~= nil and lab.fp(fscs[idx]) or 1
                                    attr_mods[e[2]] = {
                                        add = a_v,
                                        mul = m_v,
                                        final_add = fa_v,
                                        final_scaler = fs_v,
                                    }
                                end
                            end
                        end)
                    end

                    local shield_mask = nil
                    pcall(function()
                        if b.hasShield then shield_mask = lab.enum_name(b.m_shieldMask) end
                    end)

                    buffs[#buffs + 1] = {
                        uid = b.instanceUid,
                        key = b.key,
                        template_key = b.templateKey,
                        override_key = b.overrideKey,
                        stack_cnt = sc,
                        valid_stack_cnt = raw_vsc,
                        max_valid_stack_cnt = max_vsc,
                        effective_stack_cnt = eff_sc,
                        life_time = (lt and lt > 1e8) and -1 or lt,
                        remaining_time = (rt and rt > 1e8) and -1 or rt,
                        existing_time = et,
                        enabled = b.isEnabled,
                        finished = finished,
                        has_shield = b.hasShield,
                        shield_mask = shield_mask,
                        attribute_mask = attr_mask,
                        attr_modifiers = attr_mods,
                        abnormal_flag_mask = ab_flag_mask,
                        abnormal_flags = decode_flag_mask(ab_flag_mask),
                        abnormal_immune_mask = ab_imm_mask,
                        abnormal_immunes = decode_flag_mask(ab_imm_mask),
                        abnormal_anti_mask = ab_anti_mask,
                        abnormal_antis = decode_flag_mask(ab_anti_mask),
                        abnormal_combo_mask = ab_combo_mask,
                        abnormal_combos = decode_combo_mask(ab_combo_mask),
                        abnormal_combo_immune_mask = ab_combo_imm_mask,
                        abnormal_combo_immunes = decode_combo_mask(ab_combo_imm_mask),
                        source = src,
                        blackboard = lab.read_blackboard(b.blackboard),
                    }
                end
            end
        end
    end)
    table.sort(buffs, function(a, b) return (a.uid or 0) < (b.uid or 0) end)
    return buffs
end

-- === 4-Bucket Attributes.m_attributeModifiers Breakdown (A / Dp / Dt / Fp / Ft / Clamp) ===
local function describe_attr_modifier(mod)
    local info = { kind = "unknown" }
    pcall(function()
        local tname = mod:GetType().Name
        info.cs_type = tname
        if tname == "Buff" then
            info.kind = "buff"
            info.buff_uid = mod.instanceUid
            info.key = mod.key
            info.template_key = mod.templateKey
            info.enabled = mod.isEnabled
            info.stack_cnt = mod.stackCnt
            info.source = lab.entity_summary(mod.source)
        elseif mod.data ~= nil and mod.isAffecting ~= nil then
            info.kind = "skill"
            pcall(function() info.skill_id = mod.data.skillId end)
            pcall(function() info.is_affecting = mod.isAffecting end)
        elseif tname == "EPController" then
            info.kind = "ep_controller"
            pcall(function() info.is_in_break_recovery = mod.isInBreakRecovery end)
            pcall(function() info.recovery_type = lab.enum_name(mod.recoveryType) end)
        else
            info.kind = tname
        end
    end)
    return info
end

function lab.attr_breakdown(uid, id_or_prefix, side_filter, attr_keys)
    local u, kind = lab.find_unit(uid, id_or_prefix, side_filter)
    local attr = u.attributes
    if attr == nil then error("Unit has no Attributes") end
    local AttrType = CS.Torappu.AttributeType

    local target_entries = {}
    if type(attr_keys) == "table" and #attr_keys > 0 then
        for _, k in ipairs(attr_keys) do
            local e = ATTR_BY_KEY[k] or ATTR_BY_KEY[string.lower(tostring(k))] or ATTR_BY_KEY[string.upper(tostring(k))]
            if e ~= nil then
                target_entries[#target_entries + 1] = e
            end
        end
    else
        target_entries = ATTR_ENTRIES
    end

    local mod_sets = nil
    pcall(function() mod_sets = attr.m_attributeModifiers end)

    local breakdown = {}
    for _, e in ipairs(target_entries) do
        local idx, kname, ename = e[1], e[2], e[3]
        local enum_val = AttrType[ename]
        if enum_val ~= nil then
            local raw_v = nil
            local cur_v = nil
            local cur_round = nil
            local min_v = nil
            local max_v = nil
            pcall(function() raw_v = lab.fp(attr:GetRawValue(enum_val)) end)
            pcall(function() cur_v = lab.fp(attr:GetValue(enum_val)) end)
            pcall(function() cur_round = attr:GetValueRoundToInt(enum_val) end)
            pcall(function() min_v = lab.fp(attr:GetMinValue(enum_val)) end)
            pcall(function() max_v = lab.fp(attr:GetMaxValue(enum_val)) end)

            local dp = 0.0
            local dt = 1.0
            local fp_add = 0.0
            local ft = 1.0
            local sources = {}

            if mod_sets ~= nil then
                pcall(function()
                    local set_obj = mod_sets[idx]
                    if set_obj ~= nil then
                        local iter = set_obj:GetEnumerator()
                        while iter:MoveNext() do
                            local m = iter.Current
                            if m ~= nil then
                                local ok_call, applied, a, mul, fa, fs = pcall(function()
                                    return m:GetValue(enum_val)
                                end)
                                if ok_call then
                                    local a_n = lab.fp(a) or 0.0
                                    local mul_n = lab.fp(mul) or 0.0
                                    local fa_n = lab.fp(fa) or 0.0
                                    local fs_n = lab.fp(fs)
                                    if fs_n == nil then fs_n = 1.0 end
                                    local row = describe_attr_modifier(m)
                                    row.applied = applied and true or false
                                    row.add = a_n
                                    row.mul = mul_n
                                    row.final_add = fa_n
                                    row.final_scaler = fs_n
                                    if applied then
                                        dp = dp + a_n
                                        dt = dt + mul_n
                                        fp_add = fp_add + fa_n
                                        ft = ft * fs_n
                                    end
                                    sources[#sources + 1] = row
                                end
                            end
                        end
                    end
                end)
            end

            local raw_num = raw_v or 0.0
            local unclamped = (((raw_num + dp) * math.max(0.0, dt)) + fp_add) * ft
            local clamped = unclamped
            if min_v ~= nil and clamped < min_v then clamped = min_v end
            if max_v ~= nil and clamped > max_v then clamped = max_v end

            local item = {
                attr_index = idx,
                attr_enum = ename,
                raw = raw_v,
                final = cur_v,
                final_round_to_int = cur_round,
                min = min_v,
                max = max_v,
                buckets = {
                    Dp = dp,
                    Dt = dt,
                    Fp = fp_add,
                    Ft = ft,
                },
                formula_unclamped = unclamped,
                formula_clamped = clamped,
                sources = sources,
            }
            if ename == "MOVE_SPEED" then
                pcall(function() item.entity_move_speed = u.moveSpeed end)
            end
            breakdown[kname] = item
        end
    end

    return lab.json_encode({
        frame = lab.frame(),
        elapsed_seconds = lab.elapsed(),
        kind = kind,
        uid = u.instanceUid,
        id = u.id,
        attributes = breakdown,
    })
end

function lab.global_buffs()
    local bc = CS.Torappu.Battle.BattleController.instance
    if bc == nil then error("No active BattleController") end
    local out = {}
    pcall(function()
        local gbs = bc.m_globalBuffs
        if gbs == nil then return end
        local cnt = gbs.Count
        for i = 0, cnt - 1 do
            local gb = gbs[i]
            if gb ~= nil then
                local tcnt = 0
                pcall(function()
                    if gb.m_targetMap ~= nil then tcnt = gb.m_targetMap.Count end
                end)
                out[#out + 1] = {
                    uid = gb.instanceUid,
                    key = gb.key,
                    target_count = tcnt,
                    blackboard = lab.read_blackboard(gb.blackboard),
                }
            end
        end
    end)
    return lab.json_encode({
        frame = lab.frame(),
        elapsed_seconds = lab.elapsed(),
        global_buffs = out,
    })
end

function lab.inspect_unit(uid, id_or_prefix, side_filter, include_finished_buffs)
    local u, kind = lab.find_unit(uid, id_or_prefix, side_filter)
    local attr = u.attributes
    local AttrType = CS.Torappu.AttributeType
    local cur_attrs = {}
    local raw_attrs = {}
    if attr ~= nil then
        for _, entry in ipairs(ATTR_ENTRIES) do
            local kname, ename = entry[2], entry[3]
            local enum_val = AttrType[ename]
            if enum_val ~= nil then
                local ok_c, vc = pcall(function() return lab.fp(attr:GetValue(enum_val)) end)
                if ok_c and vc ~= nil then cur_attrs[kname] = vc end
                local ok_r, vr = pcall(function() return lab.fp(attr:GetRawValue(enum_val)) end)
                if ok_r and vr ~= nil then raw_attrs[kname] = vr end
            end
        end
    end
    local atk_time = nil
    pcall(function() atk_time = lab.fp(u.attackTime) end)
    if atk_time ~= nil then cur_attrs.attack_time = atk_time end
    local ent_move_spd = nil
    pcall(function() ent_move_spd = u.moveSpeed end)
    if ent_move_spd ~= nil then cur_attrs.entity_move_speed = ent_move_spd end

    -- Abnormal flags, immunities, antis, combos
    local abnormal = { flags = {}, immunes = {}, antis = {}, combos = {}, combos_strict = {} }
    if attr ~= nil then
        pcall(function()
            local AbFlag = CS.Torappu.AbnormalFlag
            for _, f in ipairs(ABNORMAL_FLAGS) do
                local ev = AbFlag[f[2]]
                if ev ~= nil then
                    if attr:GetAbnormalFlag(ev) then abnormal.flags[#abnormal.flags + 1] = f[2] end
                    if attr:GetAbnormalImmune(ev) then abnormal.immunes[#abnormal.immunes + 1] = f[2] end
                    if attr:GetAbnormalAnti(ev) then abnormal.antis[#abnormal.antis + 1] = f[2] end
                end
            end
            local AbCombo = CS.Torappu.AbnormalCombo
            for _, c in ipairs(ABNORMAL_COMBOS) do
                local ev = AbCombo[c[2]]
                if ev ~= nil then
                    if attr:GetAbnormalCombo(ev) then abnormal.combos[#abnormal.combos + 1] = c[2] end
                    if attr:GetAbnormalComboStrict(ev) then abnormal.combos_strict[#abnormal.combos_strict + 1] = c[2] end
                end
            end
        end)
    end

    -- Survival: ES barrier, minusHp, shield
    local es_val, max_es_val = 0.0, 0.0
    local minus_hp_val, max_minus_hp_val = 0.0, 0.0
    local shield_val = 0.0
    pcall(function() es_val = lab.fp(u.es) or 0.0 end)
    pcall(function() max_es_val = lab.fp(u.maxEs) or 0.0 end)
    pcall(function() minus_hp_val = lab.fp(u.minusHp) or 0.0 end)
    pcall(function() max_minus_hp_val = lab.fp(u.maxMinusHp) or 0.0 end)
    pcall(function()
        local sc = u.shieldUIController
        if sc ~= nil then
            pcall(function() sc:CalculateShieldData() end)
            shield_val = lab.fp(sc.shieldToShow) or 0.0
        end
    end)

    -- Elemental injury (EP) countdown array + EPController
    local ep_info = nil
    pcall(function()
        local max_ep = lab.fp(u.maxEp) or 1000.0
        local ep_arr = u.m_epArray
        local ep_ctrl = u.epController
        local values = {}
        if ep_arr ~= nil then
            for _, et in ipairs(ELEMENT_TYPES) do
                local rem = lab.fp(ep_arr[et[1]])
                if rem ~= nil then
                    values[et[2]] = {
                        remaining = rem,
                        accumulated = math.max(0.0, max_ep - rem),
                    }
                end
            end
        end
        local in_break = false
        local rec_type = "NONE"
        local rec_total = 0.0
        local rec_elapsed = 0.0
        if ep_ctrl ~= nil then
            pcall(function() in_break = ep_ctrl.isInBreakRecovery end)
            pcall(function() rec_type = lab.enum_name(ep_ctrl.recoveryType) end)
            pcall(function() rec_total = lab.fp(ep_ctrl.m_epRecoverTotal) or 0.0 end)
            pcall(function() rec_elapsed = lab.fp(ep_ctrl.m_epRecoverElapsed) or 0.0 end)
        end
        ep_info = {
            max_ep = max_ep,
            is_in_break_recovery = in_break,
            recovery_type = rec_type,
            recover_total = rec_total,
            recover_elapsed = rec_elapsed,
            values = values,
        }
    end)

    local gpos = nil
    pcall(function()
        local g = u.gridPosition
        gpos = { row = g.row, col = g.col }
    end)
    local mpos = nil
    pcall(function()
        local m = u.mapPosition
        mpos = { x = m.x, y = m.y }
    end)

    local skill_info = nil
    pcall(function()
        local sk = u.skill
        if sk ~= nil then
            local sid = nil
            pcall(function() sid = u.skillData.skillId end)
            local in_sk = false
            pcall(function() in_sk = u.isInSkillState end)
            local sp_val = lab.fp(u.sp)
            local max_sp = nil
            pcall(function() max_sp = u.maxSp end)
            local is_affecting = false
            pcall(function() is_affecting = sk.isAffecting end)
            local rem_dur = nil
            pcall(function() rem_dur = lab.fp(sk.remainingTime) end)
            local rem_prog = nil
            pcall(function() rem_prog = lab.fp(sk.remainingProgress) end)
            local trig_cnt = nil
            pcall(function() trig_cnt = sk.triggerCnt end)
            local begin_anim = nil
            pcall(function() begin_anim = sk.hasPlayedBeginAnim end)
            local is_ovl_skill = nil
            pcall(function() is_ovl_skill = sk.isOverloadSkill end)
            local is_ovl = nil
            pcall(function() is_ovl = sk.isOverloaded end)
            local is_retrig = nil
            pcall(function() is_retrig = sk:isRetriggerable() end)
            local sp_enough = nil
            pcall(function() sp_enough = sk.spEnough end)
            local op_trig = nil
            pcall(function() op_trig = sk:IsOpTriggerable(CS.Torappu.PlayerSide.DEFAULT) end)
            local can_use = nil
            pcall(function() can_use = sk.ownerCanUseSkill end)
            local avail_cnt = nil
            pcall(function() avail_cnt = sk.availableCnt end)
            local bullet_mode = nil
            pcall(function() bullet_mode = sk.showSpAsBulletMode end)
            local rem_cnt, max_cnt, prog_cnt = nil, nil, nil
            pcall(function() rem_cnt = sk.remainingCount end)
            pcall(function() max_cnt = sk.maxCount end)
            pcall(function() prog_cnt = sk.progressCount end)
            skill_info = {
                skill_id = sid,
                sp = sp_val,
                max_sp = max_sp,
                in_skill = in_sk,
                is_affecting = is_affecting,
                remaining_time = rem_dur,
                remaining_progress = rem_prog,
                trigger_cnt = trig_cnt,
                has_played_begin_anim = begin_anim,
                is_overload_skill = is_ovl_skill,
                is_overloaded = is_ovl,
                is_retriggerable = is_retrig,
                sp_enough = sp_enough,
                op_triggerable = op_trig,
                owner_can_use_skill = can_use,
                available_cnt = avail_cnt,
                show_sp_as_bullet_mode = bullet_mode,
                remaining_count = rem_cnt,
                max_count = max_cnt,
                progress_count = prog_cnt,
            }
        end
    end)

    local extra = {}
    pcall(function() extra.direction = lab.enum_name(u.direction) end)
    pcall(function() extra.motion_mode = lab.enum_name(u.motionMode) end)
    pcall(function() extra.side = lab.enum_name(u.side) end)
    pcall(function() extra.current_mode_index = u.currentModeIndex end)
    pcall(function() extra.current_state_id = u.currentStateId end)
    pcall(function() extra.finish_reason = lab.enum_name(u.finishReason) end)
    pcall(function() extra.is_hidden = u.isHidden end)
    pcall(function() extra.is_disappeared = u.isDisappeared end)
    pcall(function() extra.alive = u.alive end)
    pcall(function() extra.is_alive = u.isAlive end)
    pcall(function() extra.unfinished = u.unfinished end)
    pcall(function() extra.host = lab.resolve_host_summary(u) end)
    pcall(function()
        local blocker = u.blocker
        if blocker ~= nil then extra.blocker = lab.entity_summary(blocker) end
    end)

    return lab.json_encode({
        frame = lab.frame(),
        elapsed_seconds = lab.elapsed(),
        kind = kind,
        uid = u.instanceUid,
        id = u.id,
        hp = lab.fp(u.hp),
        max_hp = lab.fp(u.maxHp),
        es = es_val,
        max_es = max_es_val,
        minus_hp = minus_hp_val,
        max_minus_hp = max_minus_hp_val,
        shield_to_show = shield_val,
        ep = ep_info,
        abnormal = abnormal,
        grid_pos = gpos,
        map_pos = mpos,
        attributes = cur_attrs,
        raw_attributes = raw_attrs,
        skill = skill_info,
        extra = extra,
        buffs = lab.read_buffs(u, include_finished_buffs),
    })
end

-- === Per-card Buildable Tile Checker (Deck.Card.CheckBuildable) ===
function lab.check_buildable_tiles(card_uid, char_id, check_host, spawn_manually, ignore_advanced)
    local bc = CS.Torappu.Battle.BattleController.instance
    if bc == nil then error("No active BattleController") end
    local deck = bc:GetDeck(CS.Torappu.PlayerSide.DEFAULT)
    if deck == nil then error("Player deck unavailable") end
    local cards = deck.cards
    if cards == nil then error("Deck cards unavailable") end

    if check_host == nil then check_host = true end
    if spawn_manually == nil then spawn_manually = true end
    if ignore_advanced == nil then ignore_advanced = false end

    local card = nil
    for i = 0, cards.Length - 1 do
        local c = cards[i]
        if c ~= nil then
            if card_uid ~= nil and c.uniqueId == card_uid then
                card = c
                break
            elseif char_id ~= nil and char_id ~= "" then
                local ck = tostring(c.key or "")
                local dcid = ""
                pcall(function() dcid = tostring(c.data.charId or "") end)
                if ck == char_id or dcid == char_id then
                    card = c
                    break
                end
            end
        end
    end
    if card == nil then
        error("Card not found in deck (card_uid=" .. tostring(card_uid) .. ", char_id=" .. tostring(char_id) .. ")")
    end

    local mp = bc.map
    local h = mp.height
    local w = mp.width
    local buildable = {}
    for r = 0, h - 1 do
        for c = 0, w - 1 do
            local tile = mp:GetTile(r, c)
            if tile ~= nil then
                local ok_b, can_build = pcall(function()
                    return card:CheckBuildable(tile, check_host, spawn_manually, ignore_advanced)
                end)
                if ok_b and can_build then
                    local tk, ht, bt = "", "", ""
                    pcall(function() tk = tostring(tile.tileKey or "") end)
                    pcall(function() ht = lab.enum_name(tile.heightType) end)
                    pcall(function() bt = lab.enum_name(tile.buildableType) end)
                    buildable[#buildable + 1] = {
                        row = r,
                        col = c,
                        tile_key = tk,
                        height_type = ht,
                        buildable_type = bt,
                    }
                end
            end
        end
    end

    local cid = tostring(card.key or "")
    pcall(function() cid = tostring(card.data.charId or cid) end)
    return lab.json_encode({
        frame = lab.frame(),
        card_uid = card.uniqueId,
        char_id = cid,
        cost = card.cost,
        raw_cost = card.rawCost,
        ready_to_spawn = card.readyToSpawn,
        is_available = card.isAvailable,
        state = lab.enum_name(card.state),
        count = #buildable,
        tiles = buildable,
    })
end

-- === Live Unit Attack / Skill Range Inspector (TargetSelector.FindTiles + SelectorTrigger unwrap) ===
local function collect_range_tiles(bc, range_obj, map_pos)
    if range_obj == nil then return {} end
    local seen = {}
    local tiles = {}
    local function add_tile(tile)
        if tile == nil then return end
        local ok_g, gp = pcall(function() return tile.gridPosition end)
        if not ok_g or gp == nil then return end
        local r, c = gp.row, gp.col
        local k = tostring(r) .. "," .. tostring(c)
        if seen[k] then return end
        seen[k] = true
        local tk, ht, bt = "", "", ""
        pcall(function() tk = tostring(tile.tileKey or "") end)
        pcall(function() ht = lab.enum_name(tile.heightType) end)
        pcall(function() bt = lab.enum_name(tile.buildableType) end)
        tiles[#tiles + 1] = {
            row = r,
            col = c,
            tile_key = tk,
            height_type = ht,
            buildable_type = bt,
        }
    end
    -- Unwrap SelectorTrigger -> TargetSelector via .selector or private .m_selector when present
    local sel = range_obj
    pcall(function()
        if range_obj.selector ~= nil then
            sel = range_obj.selector
        elseif range_obj.m_selector ~= nil then
            sel = range_obj.m_selector
        end
    end)
    if map_pos ~= nil and sel ~= nil then
        pcall(function()
            local lst = sel:FindTiles(map_pos)
            if lst ~= nil then
                for i = 0, lst.Count - 1 do
                    add_tile(lst[i])
                end
            end
        end)
    end
    if #tiles == 0 then
        pcall(function()
            bc.map:FilterTiles(range_obj, add_tile)
        end)
    end
    table.sort(tiles, function(a, b)
        if a.row ~= b.row then return a.row < b.row end
        return a.col < b.col
    end)
    return tiles
end

function lab.unit_range(uid, id_or_prefix, side_filter)
    local bc = CS.Torappu.Battle.BattleController.instance
    if bc == nil then error("No active BattleController") end
    local u, kind = lab.find_unit(uid, id_or_prefix, side_filter)
    local gpos = nil
    pcall(function()
        local g = u.gridPosition
        gpos = { row = g.row, col = g.col }
    end)
    local mpos = nil
    pcall(function() mpos = u.mapPosition end)

    local cur_range = nil
    pcall(function() cur_range = u.rangeToShow end)
    local base_tiles = collect_range_tiles(bc, cur_range, mpos)

    local sk_tiles = {}
    local in_sk = false
    local sk_affecting = false
    local sk_id = nil
    pcall(function() in_sk = u.isInSkillState end)
    pcall(function() sk_id = u.skillData.skillId end)
    pcall(function()
        if u.skill ~= nil then
            pcall(function() sk_affecting = u.skill.isAffecting end)
            if u.skill.rangeToShow ~= nil then
                sk_tiles = collect_range_tiles(bc, u.skill.rangeToShow, mpos)
            end
        end
    end)

    -- Active tiles: when skill is active and defines its own rangeToShow (e.g. Virtuosa S3 aura), use skill_tiles
    local active_tiles = ((in_sk or sk_affecting) and #sk_tiles > 0) and sk_tiles or base_tiles

    return lab.json_encode({
        frame = lab.frame(),
        kind = kind,
        uid = u.instanceUid,
        id = u.id,
        grid_pos = gpos,
        direction = lab.enum_name(u.direction),
        in_skill = in_sk or sk_affecting,
        skill_id = sk_id,
        count = #active_tiles,
        tiles = active_tiles,
        base_count = #base_tiles,
        base_tiles = base_tiles,
        skill_count = #sk_tiles,
        skill_tiles = sk_tiles,
    })
end

-- === Structured Mechanics Tracer ===
local function push_event(ev)
    lab.trace_seq = lab.trace_seq + 1
    ev.seq = lab.trace_seq
    ev.frame = lab.frame()
    ev.time = lab.elapsed()
    local buf = lab.trace_buf
    buf[#buf + 1] = ev
    if #buf > lab.trace_max then
        table.remove(buf, 1)
    end
end

local function record_apply_modifier_event(target_ent, mod, applied, pre_delta_type, hp_before, es_before)
    if not lab.trace_enabled then return end
    pcall(function()
        local ttype = lab.enum_name(mod.targetType)
        local is_cancelled = mod.isCancelled and true or false
        local flags = lab.to_int(mod.sharedFlagMask)
        local is_skipped = bit_is_set(flags, 7) -- SKIP_MODIFIER_EVENT (128)

        -- Determine semantic kind using targetType + pre_delta_type (preserved even when Cancel() flips deltaType to CANCELLED)
        local kind = nil
        if is_cancelled then
            if not lab.trace_kinds.cancelled then return end
            kind = "cancelled"
        elseif is_skipped and ttype == "HP" then
            if not lab.trace_kinds.skipped then return end
            kind = "skipped"
        elseif ttype == "HP" then
            if pre_delta_type == "ADD" or mod.isHeal then
                if not lab.trace_kinds.heal then return end
                kind = "heal"
            else
                if not lab.trace_kinds.damage then return end
                kind = "damage"
            end
        elseif ttype == "EP" then
            if mod.isElementDamage then
                if not lab.trace_kinds.ep_damage then return end
                kind = "ep_damage"
            elseif mod.isElementHeal then
                if not lab.trace_kinds.ep_heal then return end
                kind = "ep_heal"
            elseif pre_delta_type == "MINUS" then
                if not lab.trace_kinds.ep_heal then return end
                kind = "ep_heal"
            else
                if not lab.trace_kinds.ep_damage then return end
                kind = "ep_damage"
            end
        elseif ttype == "SP" then
            if not lab.trace_kinds.sp then return end
            kind = "sp_change"
        else
            return
        end

        local src = lab.entity_summary(mod.source)
        local src_owner = lab.resolve_host_summary(mod.source)
        local tgt = lab.entity_summary(target_ent)
        local hp_after, es_after, minus_hp_after = nil, nil, nil
        pcall(function() hp_after = lab.fp(target_ent.hp) end)
        pcall(function() es_after = lab.fp(target_ent.es) end)
        pcall(function() minus_hp_after = lab.fp(target_ent.minusHp) end)

        push_event({
            kind = kind,
            applied = applied and true or false,
            target_type = ttype,
            pre_delta_type = pre_delta_type,
            is_skipped_event = is_skipped,
            source = src,
            source_owner = src_owner,
            target = tgt,
            damage_type = lab.enum_name(mod.damageType),
            element_type = lab.enum_name(mod.elementType),
            apply_way = lab.enum_name(mod.applyWay),
            attack_type = lab.enum_name(mod.attackType),
            origin_atk = lab.fp(mod.originAtk),
            origin_value = lab.fp(mod.originValue),
            value = lab.fp(mod.value),
            final_delta = lab.fp(mod.finalDelta),
            real_delta = lab.fp(mod.realDelta),
            extra_data = lab.fp(mod.extraData),
            shared_flag_mask = flags,
            ignore_for_sp = mod.ignoreForSp and true or false,
            is_critical = mod.isCritical and true or false,
            is_cancelled = is_cancelled,
            cancel_reason = lab.enum_name(mod.cancelReason),
            target_hp_before = hp_before,
            target_hp_after = hp_after,
            target_es_before = es_before,
            target_es_after = es_after,
            target_minus_hp_after = minus_hp_after,
        })
    end)
end

function lab.ensure_trace_hooks()
    if lab.trace_hooks_installed then return end
    lab.trace_hooks_installed = true

    -- Unified Entity.ApplyModifier hook (legacy Lua fallback only; primary tracing & custom engine run in pure C++)
    util.hotfix_ex(CS.Torappu.Battle.Entity, 'ApplyModifier', function(self, modifier, force)
        local pre_delta = ""
        local hp_before, es_before = nil, nil
        if lab.trace_enabled then
            pcall(function() pre_delta = lab.enum_name(modifier.deltaType) end)
            pcall(function() hp_before = lab.fp(self.hp) end)
            pcall(function() es_before = lab.fp(self.es) end)
        end
        local applied, out_mod = self:ApplyModifier(modifier, force)
        local mod = out_mod or modifier
        record_apply_modifier_event(self, mod, applied, pre_delta, hp_before, es_before)
        -- God mode post-top-up (SetHpInternal hook already guaranteed survival during lethal hits)
        if lab.god_uids[self.instanceUid] then
            pcall(function()
                if lab.enum_name(mod.targetType) == "HP" and pre_delta == "MINUS" then
                    self:SetHpDirectly(self.maxHp)
                end
            end)
        end
        return applied, mod
    end)

    -- God-mode survival guard inside Entity.SetHpInternal (legacy Lua fallback only)
    util.hotfix_ex(CS.Torappu.Battle.Entity, 'SetHpInternal', function(self, value, force, noSource, skipReborn)
        if lab.god_uids[self.instanceUid] then
            local v = lab.fp(value)
            if v ~= nil and v < 1.0 then
                value = lab.to_fp(1.0)
            end
        end
        return self:SetHpInternal(value, force, noSource, skipReborn)
    end)

    -- Passive HP regeneration hook (Entity._UpdateHpRecovery bypasses ApplyModifier per static Wiki)
    util.hotfix_ex(CS.Torappu.Battle.Entity, '_UpdateHpRecovery', function(self, deltaTime)
        if not (lab.trace_enabled and lab.trace_kinds.hp_recovery) then
            self:_UpdateHpRecovery(deltaTime)
            return
        end
        local hp_before = nil
        pcall(function() hp_before = lab.fp(self.hp) end)
        self:_UpdateHpRecovery(deltaTime)
        local hp_after = nil
        pcall(function() hp_after = lab.fp(self.hp) end)
        if hp_before ~= nil and hp_after ~= nil and hp_after > hp_before then
            push_event({
                kind = "hp_recovery",
                target = lab.entity_summary(self),
                delta = hp_after - hp_before,
                target_hp_before = hp_before,
                target_hp_after = hp_after,
            })
        end
    end)

    -- Elemental break hook (Entity.EPController.OnElementBreak)
    util.hotfix_ex(CS.Torappu.Battle.Entity.EPController, 'OnElementBreak', function(self, curEPDamageType)
        local was_in_break = false
        pcall(function() was_in_break = self.isInBreakRecovery end)
        self:OnElementBreak(curEPDamageType)
        if not was_in_break and lab.trace_enabled and lab.trace_kinds.ep_break then
            pcall(function()
                push_event({
                    kind = "ep_break",
                    target = lab.entity_summary(self.m_owner),
                    element_type = lab.enum_name(curEPDamageType),
                    is_in_break_recovery = self.isInBreakRecovery,
                    recover_total = lab.fp(self.m_epRecoverTotal),
                })
            end)
        end
    end)

    util.hotfix_ex(CS.Torappu.Battle.Buff, 'OnStart', function(self)
        self:OnStart()
        if lab.trace_enabled and lab.trace_kinds.buff then
            pcall(function()
                local lt = lab.fp(self.lifeTime)
                push_event({
                    kind = "buff_start",
                    buff_uid = self.instanceUid,
                    key = self.key,
                    template_key = self.templateKey,
                    owner = lab.entity_summary(self.owner),
                    source = lab.entity_summary(self.source),
                    life_time = (lt and lt > 1e8) and -1 or lt,
                    stack_cnt = self.stackCnt,
                })
            end)
        end
    end)

    util.hotfix_ex(CS.Torappu.Battle.Buff, 'OnFinish', function(self, immediately)
        local r = self:OnFinish(immediately)
        if lab.trace_enabled and lab.trace_kinds.buff then
            pcall(function()
                push_event({
                    kind = "buff_end",
                    buff_uid = self.instanceUid,
                    key = self.key,
                    template_key = self.templateKey,
                    owner = lab.entity_summary(self.owner),
                    stack_cnt = self.stackCnt,
                })
            end)
        end
        return r
    end)

    util.hotfix_ex(CS.Torappu.Battle.BasicSkill, 'OnSkillStart', function(self)
        self:OnSkillStart()
        if lab.trace_enabled and lab.trace_kinds.skill then
            pcall(function()
                local owner = self.owner
                local sid = nil
                pcall(function() sid = owner.skillData.skillId end)
                push_event({
                    kind = "skill_start",
                    owner = lab.entity_summary(owner),
                    skill_id = sid,
                    sp = lab.fp(owner.sp),
                })
            end)
        end
    end)

    util.hotfix_ex(CS.Torappu.Battle.BasicSkill, 'OnSkillEnd', function(self)
        self:OnSkillEnd()
        if lab.trace_enabled and lab.trace_kinds.skill then
            pcall(function()
                local owner = self.owner
                local sid = nil
                pcall(function() sid = owner.skillData.skillId end)
                push_event({
                    kind = "skill_end",
                    owner = lab.entity_summary(owner),
                    skill_id = sid,
                    sp = lab.fp(owner.sp),
                })
            end)
        end
    end)
end

function lab.set_trace(enabled, kinds)
    lab.ensure_trace_hooks()
    lab.trace_enabled = enabled and true or false
    if type(kinds) == 'table' then
        for k, v in pairs(kinds) do
            lab.trace_kinds[k] = v and true or false
        end
    end
    return lab.json_encode({
        enabled = lab.trace_enabled,
        kinds = lab.trace_kinds,
        latest_seq = lab.trace_seq,
        buffered = #lab.trace_buf,
    })
end

function lab.read_trace(after_seq, kind_filter, limit)
    after_seq = after_seq or 0
    limit = limit or 200
    local out = {}
    local buf = lab.trace_buf
    for i = 1, #buf do
        local ev = buf[i]
        if ev.seq > after_seq then
            if kind_filter == nil or kind_filter == "" or ev.kind == kind_filter then
                out[#out + 1] = ev
                if #out >= limit then break end
            end
        end
    end
    return lab.json_encode({
        enabled = lab.trace_enabled,
        latest_seq = lab.trace_seq,
        returned = #out,
        events = out,
    })
end

function lab.clear_trace()
    lab.trace_buf = {}
    return lab.json_encode({ cleared = true, latest_seq = lab.trace_seq })
end

-- === Per-Frame Full-State Recorder (BattleController.OnTick post-tick hook) ===
local function capture_buff_digest(unit)
    local cnt = 0
    local rem_sum = 0.0
    pcall(function()
        local c = unit.buffContainer
        if c == nil then return end
        local m = c.m_buffUidMap
        if m == nil then return end
        local iter = m:GetEnumerator()
        while iter:MoveNext() do
            local b = iter.Current.Value
            if b ~= nil and not b.isFinished then
                cnt = cnt + 1
                local rt = lab.fp(b.remainingTime)
                if rt ~= nil and rt > 0 and rt < 1e8 then
                    rem_sum = rem_sum + rt
                end
            end
        end
    end)
    return cnt, rem_sum
end

local function record_frame_snapshot(bc)
    if not lab.frame_rec_enabled then return end
    pcall(function()
        local f = lab.frame()
        local t = lab.elapsed()
        local dp = bc:GetCost(CS.Torappu.PlayerSide.DEFAULT)
        local lp = bc:GetLifePoint(CS.Torappu.PlayerSide.DEFAULT)
        local um = bc.unitManager
        local chars = {}
        local enemies = {}

        if um ~= nil and um.characters ~= nil then
            local n = um.characters.count
            for i = 0, n - 1 do
                local u = um.characters[i]
                if u ~= nil and u.isAlive then
                    local mp = u.mapPosition
                    local sp_v = 0.0
                    local in_sk = 0
                    local ammo = -1
                    pcall(function() sp_v = lab.fp(u.sp) or 0.0 end)
                    pcall(function() in_sk = u.isInSkillState and 1 or 0 end)
                    pcall(function()
                        if u.skill ~= nil then
                            local rc = u.skill.remainingCount
                            if rc ~= nil then ammo = rc end
                        end
                    end)
                    local bcnt, brem = capture_buff_digest(u)
                    chars[#chars + 1] = {
                        u.instanceUid,
                        lab.fp(u.hp) or 0.0,
                        lab.fp(u.es) or 0.0,
                        sp_v,
                        mp.x,
                        mp.y,
                        u.currentStateId,
                        in_sk,
                        ammo,
                        bcnt,
                        brem,
                    }
                end
            end
            table.sort(chars, function(a, b) return a[1] < b[1] end)
        end

        if um ~= nil and um.enemies ~= nil then
            local n = um.enemies.count
            for i = 0, n - 1 do
                local u = um.enemies[i]
                if u ~= nil and u.isAlive then
                    local mp = u.mapPosition
                    local vx, vy = 0.0, 0.0
                    pcall(function()
                        local rb = u.rigidbody2D
                        if rb ~= nil then
                            local v = rb.velocity
                            vx = v.x
                            vy = v.y
                        end
                    end)
                    local ep_dark = 0.0
                    pcall(function()
                        local arr = u.m_epArray
                        if arr ~= nil then ep_dark = lab.fp(arr[4]) or 0.0 end
                    end)
                    local freason = "NONE"
                    pcall(function() freason = lab.enum_name(u.finishReason) or "NONE" end)
                    local bcnt, brem = capture_buff_digest(u)
                    enemies[#enemies + 1] = {
                        u.instanceUid,
                        lab.fp(u.hp) or 0.0,
                        mp.x,
                        mp.y,
                        vx,
                        vy,
                        u.currentStateId,
                        u.alive and 1 or 0,
                        freason,
                        ep_dark,
                        bcnt,
                        brem,
                    }
                end
            end
            table.sort(enemies, function(a, b) return a[1] < b[1] end)
        end

        local buf = lab.frame_rec_buf
        buf[#buf + 1] = {
            f = f,
            t = t,
            dp = dp,
            lp = lp,
            chars = chars,
            enemies = enemies,
        }
        if #buf > lab.frame_rec_max then
            table.remove(buf, 1)
        end
    end)
end

function lab.set_frame_recorder(enabled, clear)
    if not lab.frame_rec_hook_installed then
        lab.frame_rec_hook_installed = true
        util.hotfix_ex(CS.Torappu.Battle.BattleController, 'OnTick', function(self)
            self:OnTick()
            record_frame_snapshot(self)
        end)
    end
    if clear then
        lab.frame_rec_buf = {}
    end
    lab.frame_rec_enabled = enabled and true or false
    return lab.json_encode({
        enabled = lab.frame_rec_enabled,
        buffered = #lab.frame_rec_buf,
    })
end

function lab.read_frame_log(after_frame, limit)
    after_frame = after_frame or -1
    limit = limit or 150
    local out = {}
    local buf = lab.frame_rec_buf
    local last_f = after_frame
    for i = 1, #buf do
        local row = buf[i]
        if row.f > after_frame then
            out[#out + 1] = row
            last_f = row.f
            if #out >= limit then break end
        end
    end
    local total_last = (#buf > 0) and buf[#buf].f or -1
    return lab.json_encode({
        enabled = lab.frame_rec_enabled,
        buffered = #buf,
        returned = #out,
        last_frame = last_f,
        latest_frame = total_last,
        frames = out,
    })
end

-- === AVG Auto-Skip ===
function lab.set_skip_avg(enabled)
    lab.avg_skip_enabled = enabled and true or false
    __ark_lab_early_skip_avg = lab.avg_skip_enabled
    if not lab.avg_hook_installed and not __ark_lab_early_skip_avg_hooked then
        lab.avg_hook_installed = true
        __ark_lab_early_skip_avg_hooked = true
        util.hotfix_ex(CS.Torappu.AVG.AVG, 'StartStory', function(self, a, b, c)
            if lab.avg_skip_enabled then
                if b ~= nil then
                    pcall(function() b(nil) end)
                end
                return
            end
            if c ~= nil then
                self:StartStory(a, b, c)
            else
                self:StartStory(a, b)
            end
        end)
    end
    return lab.json_encode({ skip_avg = lab.avg_skip_enabled })
end

-- === Sandbox Lab Shortcuts ===
function lab.set_cost(target_cost)
    local bc = CS.Torappu.Battle.BattleController.instance
    local side = CS.Torappu.PlayerSide.DEFAULT
    local cur = bc:GetCost(side)
    local delta = math.floor(target_cost - cur)
    if delta ~= 0 then
        bc.costManager:AddCostCheatOnly(delta, side)
    end
    return lab.json_encode({ cost_before = cur, cost_after = bc:GetCost(side) })
end

function lab.set_sp(uid, id_str, sp_val)
    local u = lab.find_unit(uid, id_str, "character")
    local before = lab.fp(u.sp)
    local target = sp_val
    if target == nil then
        target = u.maxSp
    end
    u:DoSetSpInternal(lab.to_fp(target), true)
    return lab.json_encode({
        uid = u.instanceUid,
        id = u.id,
        sp_before = before,
        sp_after = lab.fp(u.sp),
        max_sp = u.maxSp,
    })
end

function lab.set_hp(uid, id_str, hp_val, side_filter)
    -- NOTE: Calls Entity.SetHpDirectly (per static Wiki: bypasses minusHp & OnHpZero; does NOT kill on 0).
    -- Use lab.kill() to trigger real OnHpZero / death / reborn.
    local u = lab.find_unit(uid, id_str, side_filter)
    local before = lab.fp(u.hp)
    u:SetHpDirectly(lab.to_fp(hp_val))
    return lab.json_encode({
        uid = u.instanceUid,
        id = u.id,
        hp_before = before,
        hp_after = lab.fp(u.hp),
        max_hp = lab.fp(u.maxHp),
        alive = u.alive,
        is_alive = u.isAlive,
        finish_reason = lab.enum_name(u.finishReason),
    })
end

function lab.kill(uid, id_str, side_filter, skip_reborn, mode)
    local u = lab.find_unit(uid, id_str, side_filter)
    local before_hp = lab.fp(u.hp)
    local u_uid = u.instanceUid
    local u_id = u.id
    -- Clear god_mode if set so kill succeeds deterministically
    lab.god_uids[u_uid] = nil
    mode = mode or "hp_zero"
    skip_reborn = skip_reborn and true or false
    if mode == "finish" then
        u:FinishMe(CS.Torappu.Battle.Entity.FinishReason.HP_ZERO_WITH_NO_SOURCE)
    else
        local max_hp = lab.fp(u.maxHp) or 0.0
        local max_minus = 0.0
        pcall(function() max_minus = lab.fp(u.maxMinusHp) or 0.0 end)
        local lethal_val = -(max_hp + max_minus + 1.0)
        u:SetHpInternal(lab.to_fp(lethal_val), true, true, skip_reborn)
    end
    local alive_after = false
    local is_alive_after = false
    local unfinished_after = false
    local hp_after = 0.0
    local state_after = nil
    local reason_after = nil
    pcall(function() alive_after = u.alive end)
    pcall(function() is_alive_after = u.isAlive end)
    pcall(function() unfinished_after = u.unfinished end)
    pcall(function() hp_after = lab.fp(u.hp) end)
    pcall(function() state_after = u.currentStateId end)
    pcall(function() reason_after = lab.enum_name(u.finishReason) end)
    return lab.json_encode({
        uid = u_uid,
        id = u_id,
        mode = mode,
        skip_reborn = skip_reborn,
        hp_before = before_hp,
        hp_after = hp_after,
        alive = alive_after,
        is_alive = is_alive_after,
        unfinished = unfinished_after,
        current_state_id = state_after,
        finish_reason = reason_after,
    })
end

function lab.set_god_mode(uid, id_str, enabled)
    lab.ensure_trace_hooks()
    local u = lab.find_unit(uid, id_str, nil)
    if enabled then
        lab.god_uids[u.instanceUid] = true
    else
        lab.god_uids[u.instanceUid] = nil
    end
    return lab.json_encode({
        uid = u.instanceUid,
        id = u.id,
        god_mode = lab.god_uids[u.instanceUid] == true,
    })
end

function lab.add_buff(uid, id_str, buff_key, side_filter, bb_table)
    local u = lab.find_unit(uid, id_str, side_filter)
    local bb = nil
    if type(bb_table) == 'table' then
        bb = CS.Torappu.Blackboard()
        for k, v in pairs(bb_table) do
            if type(v) == 'string' then
                bb:Assign(k, v)
            elseif type(v) == 'number' then
                bb:Assign(k, v)
            end
        end
    end
    local b = u:AddBuffById(buff_key, u, nil, bb)
    return lab.json_encode({
        uid = u.instanceUid,
        id = u.id,
        buff_key = buff_key,
        added = b ~= nil,
        buff_uid = b ~= nil and b.instanceUid or nil,
    })
end

function lab.remove_buff(uid, id_str, buff_key, side_filter)
    local u = lab.find_unit(uid, id_str, side_filter)
    u:RemoveBuffs(buff_key, false, true, 1)
    return lab.json_encode({
        uid = u.instanceUid,
        id = u.id,
        buff_key = buff_key,
        removed = true,
    })
end

function lab.spawn_enemy(enemy_id, route_index, level)
    local bc = CS.Torappu.Battle.BattleController.instance
    route_index = route_index or 0
    level = level or 0
    local edb = CS.Torappu.EnemyDB.instance
    local ok_e, edata = edb:TryGet(enemy_id, level)
    if not ok_e or edata == nil then
        error("EnemyDB.TryGet failed for " .. tostring(enemy_id) .. " lvl=" .. tostring(level))
    end
    local hb = nil
    pcall(function()
        local dict = CS.Torappu.EnemyHandBookDB.data.enemyData
        if dict ~= nil then
            local ok_h, hval = dict:TryGetValue(enemy_id)
            if ok_h then hb = hval end
        end
    end)
    -- Scheduler.SchedulerSnapshot is a C# value type (struct); pass default instance instead of nil.
    local snap = CS.Torappu.Battle.Scheduler.SchedulerSnapshot()
    local opts = CS.Torappu.Battle.Enemy.Options()
    local spawned = bc:CreateEnemy(edata, hb, snap, route_index, opts, false)
    if spawned == nil then
        error("BattleController.CreateEnemy returned nil for " .. tostring(enemy_id) .. " route=" .. tostring(route_index))
    end
    return lab.json_encode({
        uid = spawned.instanceUid,
        id = spawned.id,
        hp = lab.fp(spawned.hp),
        max_hp = lab.fp(spawned.maxHp),
        route_index = route_index,
    })
end

return lab.json_encode({ loaded = true, version = lab.version })
