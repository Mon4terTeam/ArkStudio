# Arknights 2.8.01 Offline Theme Adapter Framework (`theme_adapters/`)

Offline Python layer that translates Arknights map theme assets (`arts/maps/map_*`, scene ABs, `stage_table.json` `MapThemes`, global rendering profiles) into portable, self-contained `theme_pack/` bundles + `map_config.json` consumed by the pure-C++20 `ark-battle/native/custom_map/` runtime engine.

## Boundary Contract
- **ThemeAdapters (this directory, offline Python)**: MAY perform theme-specific multi-object mesh fusion (`SceneMeshIndex.export_fused_arkm`), directional backface audits, shader-family classification, multi-biome/day-night variant switching, and coordinate-free architectural grammar authoring.
- **C++20 `custom_map/` engine**: Strictly zero theme hardcoding, zero XLua, zero per-frame polling, `/W4 /WX` clean — consumes only generic runtime primitives (`SurfaceSpec`, `WaterLayerSpec`, `AtmosphereSpec`, `EdgeTrimSpec`, `UnderSupportSpec`, `BackdropRingSpec`, `TileStyleRule`).

## Six Orthogonal Contracts (`base.py`)
1. `AssetDiscoverySpec` — Multi-AB / multi-atlas discovery + composite mesh fusion + culled-side audit.
2. `VariantAndPaletteSpec` — Day/night/biome variants + sanitized `stage_table.json` `MapThemes` hex colors.
3. `SurfaceCatalogSpec` — Shader/Keyword/RenderQueue-classified surfaces, 3D pads, `tile_key_styles` (incl. `wave_scale`, `render_queue`, `uv_scale`, `allow_null_main_tex`).
4. `LiquidAndMirrorSpec` — Physical-Z water modes + heterogeneous `water_layers[]` + planar mirrors + host sorting parity.
5. `AtmosphereAndLightingSpec` — Key light, explicit Trilight `RenderSettings` ambient (for `FORWARDBASE`-only `Torappu/Scene/Standard*` shaders), fog, `AE_*`/`PP_*` hints.
6. `ArchitectureGrammar` — Zero-coordinate `edge_trims`, `under_supports`, `backdrop_ring`, `preserve_animated_props`, plus explicit `host_requirements` & `fallback_strategy`.

## CLI Usage
```bash
# Regenerate 128-theme catalog JSON + THEME_COVERAGE.md from local ABs
ark-battle/.venv/bin/python ark-battle/tools/theme_adapters/catalog.py

# List registered family adapters & 128-theme tier breakdown
PYTHONPATH=ark-battle/tools ark-battle/.venv/bin/python -m theme_adapters.cli list

# Export a portable theme_pack/ + map_config.json
PYTHONPATH=ark-battle/tools ark-battle/.venv/bin/python -m theme_adapters.cli export \
    --theme map_latelan --variant sunlit --out /tmp/theme_packs/latelan
```

## Coverage Matrix
See [`THEME_COVERAGE.md`](./THEME_COVERAGE.md) and [`theme_catalog.json`](./theme_catalog.json) for the full 128-theme Tier A / Tier B / Tier C breakdown.
