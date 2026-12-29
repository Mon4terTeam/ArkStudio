#include "empty_battle_scene.h"

#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <array>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <string_view>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Class;
using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::MethodId;
using native::Rect;
using native::Vector3;

Object* LoadCommonResource(Runtime& rt, std::string_view path) {
    Object* s = rt.NewString(path);
    std::array<void*, 1> args{s};
    Object* asset = rt.Call(nullptr, rt.FindBoundMethod(MethodId::LoadResource), args);
    if (!asset) {
        throw std::runtime_error("Zero-Shell empty_scene failed to load common resource: " +
                                 std::string(path));
    }
    return asset;
}

Object* LoadCommonComponent(Runtime& rt, std::string_view path, Class* comp_cls) {
    Object* asset = LoadCommonResource(rt, path);
    if (rt.IsInstance(asset, comp_cls)) {
        return asset;
    }
    auto* go_cls = rt.FindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
    if (rt.IsInstance(asset, go_cls)) {
        Object* sys_t = rt.ClassTypeObject(comp_cls);
        std::array<void*, 1> ga{sys_t};
        if (Object* comp = rt.Call(asset, rt.FindBoundMethod(MethodId::GetComponent), ga)) {
            return comp;
        }
    }
    throw std::runtime_error("Zero-Shell empty_scene could not resolve component " +
                             rt.ClassName(comp_cls) + " from resource: " + std::string(path));
}

Object* LoadCommonSprite(Runtime& rt, std::string_view path) {
    auto* sprite_cls = rt.FindClass("UnityEngine", "Sprite", "UnityEngine.CoreModule");
    Object* s = rt.NewString(path);
    std::array<void*, 1> args{s};
    if (Object* arr = rt.Call(nullptr, rt.FindBoundMethod(MethodId::LoadAllResources), args)) {
        const std::size_t n = rt.ArrayLength(arr);
        for (std::size_t i = 0; i < n; ++i) {
            if (Object* elem = rt.ArrayGetValue(arr, i)) {
                if (rt.IsInstance(elem, sprite_cls)) {
                    return elem;
                }
            }
        }
    }
    // Fallback to single Load in case the asset bundle exports Sprite as the primary asset.
    if (Object* single = rt.Call(nullptr, rt.FindBoundMethod(MethodId::LoadResource), args)) {
        if (rt.IsInstance(single, sprite_cls)) {
            return single;
        }
    }
    return nullptr;
}

Object* MakeGameObject(Runtime& rt, std::string_view name, Object* parent_tf,
                       bool active_self, std::int32_t layer = 0,
                       Vector3 local_pos = {0.0f, 0.0f, 0.0f}) {
    auto* go_cls = rt.FindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
    Object* go = rt.New(go_cls, false);
    Object* nstr = rt.NewString(name);
    std::array<void*, 1> cargs{nstr};
    rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectCtorName), cargs);

    if (!active_self) {
        bool act = false;
        std::array<void*, 1> aargs{&act};
        rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectSetActive), aargs);
    }
    if (layer != 0) {
        std::int32_t lyr = layer;
        std::array<void*, 1> largs{&lyr};
        rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectSetLayer), largs);
    }

    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    if (parent_tf) {
        bool world_stays = false;
        std::array<void*, 2> pargs{parent_tf, &world_stays};
        rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetParent), pargs);
    }
    if (local_pos.x != 0.0f || local_pos.y != 0.0f || local_pos.z != 0.0f) {
        std::array<void*, 1> lpargs{&local_pos};
        rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalPosition), lpargs);
    }
    return go;
}

Object* GetTransform(Runtime& rt, Object* go) {
    return rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
}

Object* AddComp(Runtime& rt, Object* go, Class* comp_cls) {
    Object* sys_t = rt.ClassTypeObject(comp_cls);
    std::array<void*, 1> args{sys_t};
    Object* comp = rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), args);
    if (!comp) {
        throw std::runtime_error("Zero-Shell empty_scene failed to AddComponent: " +
                                 rt.ClassName(comp_cls));
    }
    return comp;
}

void SetActive(Runtime& rt, Object* go, bool active) {
    std::array<void*, 1> args{&active};
    rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectSetActive), args);
}

template <typename T>
void SetFieldIfPresent(Runtime& rt, Object* obj, std::string_view field, const T& value) {
    if (obj && rt.HasField(rt.GetObjectClass(obj), field)) {
        rt.SetField<T>(obj, field, value);
    }
}

void SetRefIfPresent(Runtime& rt, Object* obj, std::string_view field, Object* value) {
    if (obj && rt.HasField(rt.GetObjectClass(obj), field)) {
        SetRef(rt, obj, field, value);
    }
}

void SetStrIfPresent(Runtime& rt, Object* obj, std::string_view field, std::string_view text) {
    if (obj && rt.HasField(rt.GetObjectClass(obj), field)) {
        SetStr(rt, obj, field, text);
    }
}

}  // namespace

void BootstrapEmptyBattleScene(Runtime& rt) {
    // 1. Resolve all 6 official common framework assets from already-mounted common bundles
    //    (`battle/[pack]common` and `arts/[pack]common/missing`). Zero stage scene ABs required.
    auto* ui_ctrl_cls = rt.FindClass("Torappu.Battle.UI", "UIController");
    auto* cursor_cls = rt.FindClass("Torappu.Battle", "PreviewCursor");
    auto* image_cls = rt.FindClass("UnityEngine.UI", "Image", "UnityEngine.UI");
    auto* mat_cls = rt.FindClass("UnityEngine", "Material", "UnityEngine.CoreModule");

    Object* ui_prefab = LoadCommonComponent(rt, "battle/[pack]common/prefabs/ui", ui_ctrl_cls);
    Object* range_mat = LoadCommonResource(rt, "battle/[pack]common/materials/range_material");
    if (!rt.IsInstance(range_mat, mat_cls)) {
        throw std::runtime_error("Zero-Shell empty_scene: range_material is not a UnityEngine.Material");
    }
    Object* walk_cursor = LoadCommonComponent(rt, "battle/[pack]common/prefabs/walkpreviewcursor", cursor_cls);
    Object* fly_cursor = LoadCommonComponent(rt, "battle/[pack]common/prefabs/flypreviewcursor", cursor_cls);
    Object* default_illust = LoadCommonComponent(rt, "battle/[pack]common/prefabs/illust_missing", image_cls);
    Object* default_icon = LoadCommonSprite(rt, "arts/[pack]common/missing");

    // 2. Resolve framework MonoBehaviour / Unity component classes.
    auto* etc_input_cls = rt.TryFindClass("", "ETCInput");
    auto* event_sys_cls = rt.FindClass("UnityEngine.EventSystems", "EventSystem", "UnityEngine.UI");
    auto* input_mod_cls = rt.FindClass("UnityEngine.EventSystems", "StandaloneInputModule", "UnityEngine.UI");
    auto* fps_cls = rt.FindClass("Torappu", "FpsController");
    auto* ui_loader_cls = rt.FindClass("Torappu.Battle.UI", "UILoader");
    auto* bc_cls = rt.FindClass("Torappu.Battle", "BattleController");
    auto* sched_cls = rt.FindClass("Torappu.Battle", "Scheduler");
    auto* map_cls = rt.FindClass("Torappu.Battle", "Map");
    auto* grd_cls = rt.FindClass("Torappu.Battle", "GridRangeDrawer");
    auto* mg_cls = rt.FindClass("Torappu.Battle", "MapGraphic");
    auto* death_cls = rt.FindClass("Torappu.Battle", "DeathArea");
    auto* art_cls = rt.FindClass("Torappu.Battle", "ArtCollection");
    auto* fac_cls = rt.FindClass("Torappu.Battle", "BattleFactory");
    auto* launcher_cls = rt.FindClass("Torappu.Battle", "BattleLauncher");
    auto* mf_cls = rt.FindClass("UnityEngine", "MeshFilter", "UnityEngine.CoreModule");
    auto* mr_cls = rt.FindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule");
    auto* box_col_cls = rt.FindClass("UnityEngine", "BoxCollider", "UnityEngine.PhysicsModule");
    auto* box_col2d_cls = rt.FindClass("UnityEngine", "BoxCollider2D", "UnityEngine.Physics2DModule");
    auto* tf_cls = rt.FindClass("UnityEngine", "Transform", "UnityEngine.CoreModule");

    // 3. Build every root GameObject INACTIVE first so zero Awake() fires before all
    //    serialized fields are completely wired (exact parity with deserialized .unity scenes).
    Object* input_mgr_go = nullptr;
    if (etc_input_cls) {
        input_mgr_go = MakeGameObject(rt, "InputManager", nullptr, false);
        AddComp(rt, input_mgr_go, etc_input_cls);
    }

    Object* event_sys_go = MakeGameObject(rt, "EventSystem", nullptr, false);
    Object* event_sys = AddComp(rt, event_sys_go, event_sys_cls);
    SetFieldIfPresent<bool>(rt, event_sys, "m_sendNavigationEvents", true);
    SetFieldIfPresent<std::int32_t>(rt, event_sys, "m_DragThreshold", 5);
    Object* input_mod = AddComp(rt, event_sys_go, input_mod_cls);
    SetFieldIfPresent<bool>(rt, input_mod, "m_SendPointerHoverToParent", true);
    SetStrIfPresent(rt, input_mod, "m_HorizontalAxis", "Horizontal");
    SetStrIfPresent(rt, input_mod, "m_VerticalAxis", "Vertical");
    SetStrIfPresent(rt, input_mod, "m_SubmitButton", "Submit");
    SetStrIfPresent(rt, input_mod, "m_CancelButton", "Cancel");
    SetFieldIfPresent<float>(rt, input_mod, "m_InputActionsPerSecond", 10.0f);
    SetFieldIfPresent<float>(rt, input_mod, "m_RepeatDelay", 0.5f);
    SetFieldIfPresent<bool>(rt, input_mod, "m_ForceModuleActive", false);

    // Root: BATTLE (inactive during assembly -> all children inherit inactiveInHierarchy).
    Object* battle_go = MakeGameObject(rt, "BATTLE", nullptr, false);
    Object* battle_tf = GetTransform(rt, battle_go);
    Object* fps = AddComp(rt, battle_go, fps_cls);
    SetFieldIfPresent<bool>(rt, fps, "_lockTargetFps", true);
    SetFieldIfPresent<bool>(rt, fps, "_makeNeverSleep", true);
    if (rt.HasField(fps_cls, "_targetFpsMode")) {
        SetEnumField(rt, fps, "_targetFpsMode", 0);
    }
    SetFieldIfPresent<float>(rt, fps, "_periodToProfile", 1.0f);
    SetFieldIfPresent<std::int32_t>(rt, fps, "_fpsFontSize", 36);
    SetFieldIfPresent<Color>(rt, fps, "_fpsFontColor", Color{1.0f, 1.0f, 1.0f, 1.0f});
    SetFieldIfPresent<Rect>(rt, fps, "_fpsRect", Rect{10.0f, 100.0f, 200.0f, 50.0f});

    // BATTLE/UILoader (layer 5 = UI, pos (100, 0, 0)).
    Object* ui_loader_go = MakeGameObject(rt, "UILoader", battle_tf, true, 5, {100.0f, 0.0f, 0.0f});
    Object* ui_loader = AddComp(rt, ui_loader_go, ui_loader_cls);
    SetRef(rt, ui_loader, "_uiPrefab", ui_prefab);

    // BATTLE/GAME (BattleController + Scheduler; BattleFactory._cameraFolder targets GAME so
    // native BattleFactory.CreateCamera() spawns modern CameraController directly underneath).
    Object* game_go = MakeGameObject(rt, "GAME", battle_tf, true);
    Object* game_tf = GetTransform(rt, game_go);
    Object* bc = AddComp(rt, game_go, bc_cls);
    Object* sched = AddComp(rt, game_go, sched_cls);

    // BATTLE/GAME/Map (layer 11).
    Object* map_go = MakeGameObject(rt, "Map", game_tf, true, 11);
    Object* map_tf = GetTransform(rt, map_go);
    Object* map_comp = AddComp(rt, map_go, map_cls);

    // BATTLE/GAME/Map/Anchor
    Object* anchor_go = MakeGameObject(rt, "Anchor", map_tf, true);
    Object* anchor_tf = GetTransform(rt, anchor_go);

    // BATTLE/GAME/Map/Anchor/GridRangeDrawer (MeshFilter + MeshRenderer on Map_Widget:0 + GridRangeDrawer).
    Object* grd_go = MakeGameObject(rt, "GridRangeDrawer", anchor_tf, true);
    AddComp(rt, grd_go, mf_cls);
    Object* grd_mr = AddComp(rt, grd_go, mr_cls);
    {
        std::int32_t cast_off = 0;  // ShadowCastingMode.Off
        std::array<void*, 1> ca{&cast_off};
        rt.Call(grd_mr, rt.FindBoundMethod(MethodId::RendererSetShadowCastingMode), ca);
        bool recv_sh = false;
        std::array<void*, 1> ra{&recv_sh};
        rt.Call(grd_mr, rt.FindBoundMethod(MethodId::RendererSetReceiveShadows), ra);
        ApplyRendererSortingLayer(rt, grd_mr, "Map_Widget", 0);
    }
    Object* grd = AddComp(rt, grd_go, grd_cls);
    SetRef(rt, grd, "_rangeMaterial", range_mat);
    SetFieldIfPresent<Color>(rt, grd, "_attackRangeColor", Color{1.0f, 0.501960814f, 0.0f, 1.0f});
    SetFieldIfPresent<Color>(rt, grd, "_healRangeColor", Color{0.0f, 0.784313738f, 1.0f, 1.0f});
    SetFieldIfPresent<Color>(rt, grd, "_skillRangeColor", Color{1.0f, 0.0f, 0.0f, 1.0f});
    SetFieldIfPresent<Color>(rt, grd, "_locateRangeColor", Color{1.0f, 0.0f, 0.0f, 1.0f});
    SetFieldIfPresent<Color>(rt, grd, "_overlapRangeColor", Color{1.0f, 0.282352954f, 0.0f, 1.0f});

    // BATTLE/GAME/Map/Anchor/StaticObjects
    Object* static_go = MakeGameObject(rt, "StaticObjects", anchor_tf, true);
    Object* static_tf = GetTransform(rt, static_go);

    // GraphicHolder at official Z=+0.02 + clean blank MapGraphic (0 baked meshes, 0 VFX).
    Object* graphic_holder_go = MakeGameObject(rt, "GraphicHolder", static_tf, true, 0, {0.0f, 0.0f, 0.02f});
    Object* graphic_holder_tf = GetTransform(rt, graphic_holder_go);
    Object* blank_mg_go = MakeGameObject(rt, "BlankMapGraphic", graphic_holder_tf, true);
    Object* blank_mg = AddComp(rt, blank_mg_go, mg_cls);
    {
        auto* ms_cls = rt.FieldClass(mg_cls, "_mapSettings");
        Object* map_settings = rt.New(ms_cls, true);
        if (rt.HasField(ms_cls, "cameraView")) {
            SetEnumField(rt, map_settings, "cameraView", 1);  // CameraViewLevel.MAX
        }
        SetFieldIfPresent<float>(rt, map_settings, "highlandHeight", 0.40f);
        SetFieldIfPresent<float>(rt, map_settings, "layerHeight", 9.0f);
        SetStrIfPresent(rt, map_settings, "theme", "");
        SetRef(rt, blank_mg, "_mapSettings", map_settings);

        auto* lms_cls = rt.FieldClass(mg_cls, "_lightmapSettings");
        Object* lightmap_settings = rt.New(lms_cls, true);
        SetRef(rt, blank_mg, "_lightmapSettings", lightmap_settings);

        auto* es_cls = rt.FieldClass(mg_cls, "_effectSettings");
        Object* effect_settings = rt.New(es_cls, true);
        SetStrIfPresent(rt, effect_settings, "cameraEffect", "");
        if (rt.HasField(es_cls, "mapEffects")) {
            auto* me_elem_cls = rt.ArrayElementClass(rt.FieldClass(es_cls, "mapEffects"));
            SetRef(rt, effect_settings, "mapEffects", rt.NewArray(me_elem_cls, 0));
        }
        SetRef(rt, blank_mg, "_effectSettings", effect_settings);

        auto* tg_elem_cls = rt.ArrayElementClass(rt.FieldClass(mg_cls, "_graphics"));
        SetRef(rt, blank_mg, "_graphics", rt.NewArray(tg_elem_cls, 0));
        SetRefIfPresent(rt, blank_mg, "_background", nullptr);
    }

    Object* tiles_go = MakeGameObject(rt, "Tiles", static_tf, true);
    Object* tiles_tf = GetTransform(rt, tiles_go);
    (void)MakeGameObject(rt, "Widgets", static_tf, true);

    // BATTLE/GAME/Map/Anchor/DeathAreas (layer 13, 4x BoxCollider2D resized by DeathArea.UpdateToMatch).
    Object* death_go = MakeGameObject(rt, "DeathAreas", anchor_tf, true, 13);
    Object* col_up = AddComp(rt, death_go, box_col2d_cls);
    Object* col_down = AddComp(rt, death_go, box_col2d_cls);
    Object* col_left = AddComp(rt, death_go, box_col2d_cls);
    Object* col_right = AddComp(rt, death_go, box_col2d_cls);
    Object* death_area = AddComp(rt, death_go, death_cls);
    SetRef(rt, death_area, "_up", col_up);
    SetRef(rt, death_area, "_down", col_down);
    SetRef(rt, death_area, "_left", col_left);
    SetRef(rt, death_area, "_right", col_right);

    // BATTLE/GAME/Map/Anchor/DynamicObjects
    Object* dyn_go = MakeGameObject(rt, "DynamicObjects", anchor_tf, true);
    Object* dyn_tf = GetTransform(rt, dyn_go);
    Object* enemies_tf = GetTransform(rt, MakeGameObject(rt, "Enemies", dyn_tf, true));
    Object* miscs_tf = GetTransform(rt, MakeGameObject(rt, "Miscs", dyn_tf, true));
    Object* projectiles_tf = GetTransform(rt, MakeGameObject(rt, "Projectiles", dyn_tf, true));
    Object* map_widgets_tf = GetTransform(rt, MakeGameObject(rt, "MapWidgets", dyn_tf, true));
    Object* drag_plane_tf =
        GetTransform(rt, MakeGameObject(rt, "DragPlane", dyn_tf, true, 0, {0.0f, 0.0f, -0.40f}));
    Object* effects_tf = GetTransform(rt, MakeGameObject(rt, "Effects", dyn_tf, true));
    Object* characters_tf = GetTransform(rt, MakeGameObject(rt, "Characters", dyn_tf, true));

    // BATTLE/GAME/Map/RaycastColliders (layer 11, 50x50x0.01 triggers; synced in OnBeforeMapInit).
    Object* rc_go = MakeGameObject(rt, "RaycastColliders", map_tf, true, 11);
    Object* rc_tf = GetTransform(rt, rc_go);
    auto make_raycast_plane = [&](std::string_view name, float z_pos) {
        Object* plane_go = MakeGameObject(rt, name, rc_tf, true, 11, {0.0f, 0.0f, z_pos});
        Object* box = AddComp(rt, plane_go, box_col_cls);
        Vector3 center{0.0f, 0.0f, 0.0f};
        Vector3 size{50.0f, 50.0f, 0.01f};
        bool trig = true;
        std::array<void*, 1> ca{&center};
        std::array<void*, 1> sa{&size};
        std::array<void*, 1> ta{&trig};
        rt.Call(box, rt.FindBoundMethod(MethodId::BoxColliderSetCenter), ca);
        rt.Call(box, rt.FindBoundMethod(MethodId::BoxColliderSetSize), sa);
        rt.Call(box, rt.FindBoundMethod(MethodId::ColliderSetIsTrigger), ta);
    };
    make_raycast_plane("HighlandCollider", -0.40f);
    make_raycast_plane("LowlandCollider", 0.0f);

    // BATTLE/GAME/Predefined/COST
    Object* predef_go = MakeGameObject(rt, "Predefined", game_tf, true);
    Object* predef_tf = GetTransform(rt, predef_go);
    Object* cost_tf =
        GetTransform(rt, MakeGameObject(rt, "COST", predef_tf, true, 0, {4.5f, -2.25f, -1.0f}));

    // BATTLE/RES (ArtCollection + BattleFactory)
    Object* res_go = MakeGameObject(rt, "RES", battle_tf, true);
    Object* art = AddComp(rt, res_go, art_cls);
    SetRefIfPresent(rt, art, "_defaultIcon", default_icon);
    SetRef(rt, art, "_defaultIllust", default_illust);

    Object* fac = AddComp(rt, res_go, fac_cls);
    SetRef(rt, fac, "_walkCursor", walk_cursor);
    SetRef(rt, fac, "_flyCursor", fly_cursor);
    SetRef(rt, fac, "_enemyFolder", enemies_tf);
    SetRef(rt, fac, "_characterFolder", characters_tf);
    SetRef(rt, fac, "_miscFolder", miscs_tf);
    SetRef(rt, fac, "_projectileFolder", projectiles_tf);
    SetRef(rt, fac, "_effectFolder", effects_tf);
    SetRef(rt, fac, "_mapWidgetFolder", map_widgets_tf);
    SetRef(rt, fac, "_cameraFolder", game_tf);

    // Wire Map serialized fields (empty Tiles2D; OnBeforeMapInit -> Map.ImportData populates W x H).
    SetRef(rt, map_comp, "_anchorTransform", anchor_tf);
    SetRef(rt, map_comp, "_tilesContainer", tiles_tf);
    SetRef(rt, map_comp, "_graphicContainer", graphic_holder_tf);
    {
        auto* tiles2d_cls = rt.FieldClass(map_cls, "_tiles");
        Object* tiles2d = rt.New(tiles2d_cls, false);
        auto* tile_elem_cls = rt.ArrayElementClass(rt.FieldClass(tiles2d_cls, "_tiles"));
        SetRef(rt, tiles2d, "_tiles", rt.NewArray(tile_elem_cls, 0));
        SetFieldIfPresent<std::int32_t>(rt, tiles2d, "_width", 0);
        SetFieldIfPresent<std::int32_t>(rt, tiles2d, "_height", 0);
        SetRef(rt, map_comp, "_tiles", tiles2d);
    }
    {
        auto* edge_elem_cls = rt.ArrayElementClass(rt.FieldClass(map_cls, "_blockedEdges"));
        SetRef(rt, map_comp, "_blockedEdges", rt.NewArray(edge_elem_cls, 0));
    }
    SetRef(rt, map_comp, "_deathArea", death_area);
    SetRef(rt, map_comp, "_graphic", blank_mg);
    SetFieldIfPresent<float>(rt, map_comp, "_tileMoveTime", 0.2f);
    if (rt.HasField(map_cls, "_tileMoveEase")) {
        SetEnumField(rt, map_comp, "_tileMoveEase", 6);  // DG.Tweening.Ease.OutQuad
    }

    // Wire BattleController serialized fields.
    SetRef(rt, bc, "_map", map_comp);
    SetRef(rt, bc, "_scheduler", sched);
    SetRef(rt, bc, "_factory", fac);
    SetRef(rt, bc, "_gridRangeDrawer", grd);
    SetRef(rt, bc, "_dragPlane", drag_plane_tf);
    {
        Object* predef_arr = rt.NewArray(tf_cls, 3);
        rt.ArraySetValue(predef_arr, 0, cost_tf);
        SetRef(rt, bc, "_predefinedLocations", predef_arr);
    }

    // Root: BattleSimulator (BattleLauncher reads BattleInOut.instance.input in Start()).
    Object* sim_go = MakeGameObject(rt, "BattleSimulator", nullptr, false);
    AddComp(rt, sim_go, launcher_cls);

    // 4. Activate in canonical order:
    //    InputManager -> EventSystem -> BATTLE (fires UILoader/BattleController/Map/ArtCollection
    //    Awake synchronously!) -> BattleSimulator (schedules BattleLauncher.Start()).
    if (input_mgr_go) {
        SetActive(rt, input_mgr_go, true);
    }
    SetActive(rt, event_sys_go, true);
    SetActive(rt, battle_go, true);
    SetActive(rt, sim_go, true);
}

}  // namespace ark::engine::custom_map
