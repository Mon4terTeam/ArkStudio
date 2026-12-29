#pragma once

#include "map_geometry.h"
#include "../il2cpp.h"
#include "../native_bindings.h"
#include "../unity_helpers.h"

#include <array>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace ark::engine::custom_map {

il2cpp::Object* CreatePinnedValueArray(il2cpp::Runtime& rt,
                                       il2cpp::Class* element_cls,
                                       const void* src_bytes,
                                       std::size_t element_count,
                                       std::size_t element_size);

template <typename T>
inline il2cpp::Object* CreatePinnedArray(il2cpp::Runtime& rt,
                                         il2cpp::Class* element_cls,
                                         std::span<const T> data) {
    return CreatePinnedValueArray(rt, element_cls, data.data(), data.size(), sizeof(T));
}

// GameObject & Transform helpers.
il2cpp::Object* CreateGameObject(il2cpp::Runtime& rt, std::string_view name,
                                 il2cpp::Object* parent_transform = nullptr);
std::string UnityObjectName(il2cpp::Runtime& rt, il2cpp::Object* obj);
il2cpp::Object* GetRootTransform(il2cpp::Runtime& rt, il2cpp::Object* transform);
bool IsDescendantOfTransform(il2cpp::Runtime& rt, il2cpp::Object* tf,
                             il2cpp::Object* ancestor, int max_depth = 24);

// Mesh, Texture2D & Material construction.
il2cpp::Object* CreateUnityMesh(il2cpp::Runtime& rt, std::string_view name, const MeshData& data);
// Returns UnityEngine.Rendering.IndexFormat read back from the most recent CreateUnityMesh call (1 = UInt32, 0 = UInt16, -1 = unknown).
std::int32_t LastProceduralMeshIndexFormat() noexcept;
il2cpp::Object* CreateRgba32Texture(il2cpp::Runtime& rt, std::string_view name,
                                    int width, int height,
                                    std::span<const native::Color32> pixels,
                                    bool clamp_wrap = true, bool linear = true);

// GPU texture sampling & emission compositing helpers (works on unreadable GPU-only Unity textures).
std::vector<native::Color32> SampleTextureViaGpu(il2cpp::Runtime& rt,
                                                 il2cpp::Object* src_tex,
                                                 int sample_size = 32);
il2cpp::Object* CompositeEmissionOntoAlbedo(il2cpp::Runtime& rt,
                                            il2cpp::Object* albedo_tex,
                                            il2cpp::Object* emission_tex,
                                            std::array<float, 3> emission_color);

// Clones a host scene shader onto a clean tileable texture (stripping baked lightmap
// & packed atlas secondary maps while preserving the host scene's real lighting/bloom shader).
il2cpp::Object* CloneSceneShaderMaterial(il2cpp::Runtime& rt,
                                         il2cpp::Object* source_mat,
                                         il2cpp::Object* albedo_tex,
                                         native::Color color_tint,
                                         std::string_view shader_override = {},
                                         il2cpp::Object* fallback_shader = nullptr);
il2cpp::Object* CreateTransparentOverlayMaterial(il2cpp::Runtime& rt,
                                                 il2cpp::Object* texture,
                                                 native::Color tint,
                                                 std::int32_t render_queue = 2950);

il2cpp::Object* SpawnMeshObject(il2cpp::Runtime& rt, std::string_view name,
                                il2cpp::Object* parent_transform,
                                il2cpp::Object* mesh, il2cpp::Object* material,
                                bool cast_shadows, bool receive_shadows,
                                il2cpp::Object** out_renderer = nullptr);

// Dynamically resolves UnityEngine.SortingLayer.NameToID(layer_name) (zero hardcoded IDs)
// and assigns Renderer.sortingLayerID + Renderer.sortingOrder so custom water/tiles sort
// strictly beneath GridRangeDrawer (Map_Widget) and Characters/Props (Default).
bool ApplyRendererSortingLayer(il2cpp::Runtime& rt,
                               il2cpp::Object* renderer,
                               std::string_view layer_name,
                               std::int32_t sorting_order);

// Detaches any custom TileGraphic pointers owned by a previous build before destroying the root.
void ClearTileGraphicBindings(il2cpp::Runtime& rt, il2cpp::Object* map,
                              il2cpp::Object* custom_root_transform) noexcept;

// Mounts official Torappu.Battle.Tiles.MeshTileGraphic onto an existing tile GameObject and
// registers it in tile._graphic / tile._allGraphicList (detaching any previous graphic).
bool AttachMeshTileGraphic(il2cpp::Runtime& rt,
                           il2cpp::Object* tile,
                           il2cpp::Object* go,
                           bool allow_highlight = true);

// Spawns a deployable tile's own surface MeshRenderer and mounts official
// Torappu.Battle.Tiles.MeshTileGraphic directly onto it (authentic textured green/orange
// highlight pulse with zero hooks and zero Update polling).
bool SpawnNativeHighlightableTile(il2cpp::Runtime& rt,
                                  il2cpp::Object* tile,
                                  il2cpp::Object* parent_transform,
                                  const DeployableTileSurface& surf,
                                  il2cpp::Object* terrain_material,
                                  bool cast_shadows,
                                  bool allow_highlight = true);

}  // namespace ark::engine::custom_map
