// ArkCustom/SceneRealtimeLights — PC Real-Time Multi-Light PBR Shader (DX11 SM 4.0)
// Supports up to 128 simultaneous real-time local lights in a SINGLE forward pass:
//   - Type 3: Analytic Rectangle Area Light (exact Arvo / Lambertian LTC spherical polygon
//             solid angle with horizon clipping + Karis closest-point GGX specular)
//   - Type 2: Physical Inverse-Square Point Light with smooth range window
//   - Type 0: Physical Inverse-Square Spot Light with smooth angular cone
// Plus Unity directional key light, Trilight hemisphere ambient, PBR normal/metallic/emission,
// cutout alpha-test, transparent blending, and MeshTileGraphic _Color tinting.

#define PI 3.14159265359
#define INV_PI 0.31830988618
#define MAX_ARK_LIGHTS 128
#define ARK_META_SLOT 127

// ---------------------------------------------------------------------------
// Unity 2021.3 Built-in Constant Buffers (exact layout verified from Arknights shaders)
// ---------------------------------------------------------------------------
cbuffer UnityPerCamera : register(b1)
{
    float4 _Time;                // 0
    float4 _SinTime;             // 16
    float4 _CosTime;             // 32
    float4 unity_DeltaTime;      // 48
    float3 _WorldSpaceCameraPos; // 64
    float  _PadCam0;             // 76
    float4 _ProjectionParams;    // 80
    float4 _ScreenParams;        // 96
    float4 _ZBufferParams;       // 112
    float4 unity_OrthoParams;    // 128
};

cbuffer UnityPerDraw : register(b2)
{
    float4x4 unity_ObjectToWorld;        // 0
    float4x4 unity_WorldToObject;        // 64
    float4   unity_LODFade;              // 128
    float4   unity_WorldTransformParams; // 144
    float4   _PadDraw[22];               // 160..511 -> total 512 bytes
};

cbuffer UnityPerFrame : register(b3)
{
    float4   _PadFrame[17];              // 0..271
    float4x4 unity_MatrixVP;             // 272
    float4   _PadFrame2[2];              // 336..367 -> total 368 bytes
};

cbuffer UnityLighting : register(b4)
{
    float4   _WorldSpaceLightPos0;       // 0
    float4   _PadLight[39];              // 16..639 -> total 640 bytes
};

// ---------------------------------------------------------------------------
// $Globals (auto register b0):
//   - VSMain uses ONLY _MainTex_ST & _HGShadowMatrix (2 vars -> strictly <= 21 for WineD3D!)
//   - PSMain uses strictly <= 21 vars (WineD3D DX11 breaks opaque ambient above 21 $Globals vars!)
// ---------------------------------------------------------------------------
float4 _MainTex_ST;
#ifdef ARK_VS_ONLY
float4x4 _HGShadowMatrix;   // VS-only global set by Torappu.Rendering.HighlightCamera
#else
float4 _Color;
float4 _EmissionColor;
float4 _LightColor0;

float  _Metallic;
float  _Glossiness;
float  _GlossMapScale;
float  _BumpScale;
float  _Cutoff;
float  _Mode;
float  _ArkLightCount;
float  _ArkAreaScale;
float  _ArkPointScale;

float4 _ArkAmbientSky;
float4 _ArkAmbientEquator;
float4 _ArkAmbientGround;
float4 _ArkDirLightScale; // .x = dir scale, .y = spec scale, .z = knee, .w = exposure

float4 _ArkLightPosRange[MAX_ARK_LIGHTS];   // xyz = world pos, w = range
float4 _ArkLightColorType[MAX_ARK_LIGHTS];  // rgb = linear color * intensity, w = type (0=Spot, 2=Point, 3=Area)
float4 _ArkLightDirW[MAX_ARK_LIGHTS];       // Area: xyz = right, w = halfWidth  | Spot: xyz = forward, w = cosOuter
float4 _ArkLightUpH[MAX_ARK_LIGHTS];        // Area: xyz = up,    w = halfHeight | Spot: xyz = 0,       w = cosInner
#endif

Texture2D    _MainTex          : register(t0);
SamplerState sampler_MainTex   : register(s0);

Texture2D    _BumpMap          : register(t1);
SamplerState sampler_BumpMap   : register(s1);

Texture2D    _MetallicGlossMap : register(t2);
SamplerState sampler_MetallicGlossMap : register(s2);

Texture2D    _EmissionMap      : register(t3);
SamplerState sampler_EmissionMap : register(s3);

Texture2D    _ShadowMapTexture : register(t4);
SamplerState sampler_ShadowMapTexture : register(s4);

Texture2D    _ArkHeightMap     : register(t5);
SamplerState sampler_ArkHeightMap : register(s5);

Texture2D    _HGHighlightMap   : register(t6);
SamplerState sampler_HGHighlightMap : register(s6);

// ---------------------------------------------------------------------------
// Vertex Shader
// ---------------------------------------------------------------------------
struct VSIn
{
    float4 pos     : POSITION;
    float3 normal  : NORMAL;
    float4 tangent : TANGENT;
    float4 color   : COLOR;
    float2 uv0     : TEXCOORD0;
};

struct PSIn
{
    float4 clipPos   : SV_POSITION;
    float2 uv        : TEXCOORD0;
    float3 worldPos  : TEXCOORD1;
    float3 worldN    : TEXCOORD2;
    float3 worldT    : TEXCOORD3;
    float3 worldB    : TEXCOORD4;
    float4 vertColor : TEXCOORD5;
    float4 screenPos : TEXCOORD6;
    float2 hlUV      : TEXCOORD7;
};

PSIn VSMain(VSIn v)
{
    PSIn o;
    // Unity matrices in DX11 CBs are column-major: mul(unity_ObjectToWorld, float4(pos,1))
    float4 wp = mul(unity_ObjectToWorld, float4(v.pos.xyz, 1.0));
    o.clipPos = mul(unity_MatrixVP, wp);
    o.worldPos = wp.xyz;
    o.uv = v.uv0 * _MainTex_ST.xy + _MainTex_ST.zw;
    // Exact Torappu/Scene/StandardHighlight projection for HighlightCamera's _HGHighlightMap
#ifdef ARK_VS_ONLY
    o.hlUV = mul(_HGShadowMatrix, wp).xy;
#else
    o.hlUV = float2(0.0, 0.0);
#endif

    // Exact Unity ComputeScreenPos for SHADOWS_SCREEN (_ShadowMapTexture)
    float4 sp = o.clipPos * 0.5;
    sp.xy = float2(sp.x, sp.y * _ProjectionParams.x) + sp.w;
    sp.zw = o.clipPos.zw;
    o.screenPos = sp;

    // World normal = normalize(v.normal * (float3x3)unity_WorldToObject) (transpose inverse!)
    float3 wn = normalize(float3(
        dot(v.normal, unity_WorldToObject[0].xyz),
        dot(v.normal, unity_WorldToObject[1].xyz),
        dot(v.normal, unity_WorldToObject[2].xyz)
    ));
    float3 wt = mul((float3x3)unity_ObjectToWorld, v.tangent.xyz);
    float tLen = max(1e-5, length(wt));
    wt /= tLen;
    // Orthogonalize tangent against normal
    wt = normalize(wt - wn * dot(wn, wt));
    float tSign = v.tangent.w * unity_WorldTransformParams.w;
    if (abs(tSign) < 0.1) tSign = 1.0;
    float3 wb = cross(wn, wt) * tSign;

    o.worldN = wn;
    o.worldT = wt;
    o.worldB = wb;
    o.vertColor = v.color;
    return o;
}

// ---------------------------------------------------------------------------
// Analytic Helpers
// ---------------------------------------------------------------------------
float3 SrgbToLinear(float3 c)
{
    return pow(max(c, 0.0), 2.2);
}

float3 LinearToSrgb(float3 c)
{
    return pow(max(c, 0.0), 1.0 / 2.2);
}

// Fast exact vector irradiance contribution of spherical edge (v1 -> v2) (Heitz / Arvo)
float3 IntegrateEdgeVec(float3 v1, float3 v2)
{
    float x = clamp(dot(v1, v2), -0.99999, 0.99999);
    float y = abs(x);
    // Cubic rational approximation of acos(x)/sqrt(1-x^2) accurate to < 1e-4 across [-1, 1]
    float a = 0.8543985 + (0.4965155 + 0.0145206 * y) * y;
    float b = 3.4175940 + (4.1616724 + y) * y;
    float v = a / b;
    float theta_sintheta = (x > 0.0) ? v : (0.5 * rsqrt(max(1.0 - x * x, 1e-7)) - v);
    return cross(v1, v2) * theta_sintheta;
}

// Exact horizon-clipped Lambertian Rectangle Area Light irradiance factor (LTC with M = I).
// Branchless 16-case Heitz quad clip (zero dynamic array indexing -> fast compile & fast GPU!).
// Note: IntegrateEdgeVec ALREADY includes 1 / (2 * PI), so |dot(N, sum)| equals exact E / (PI * L_e) in [0, 1].
float EvalRectAreaDiffuse(float3 P, float3 N, float3 L0, float3 L1, float3 L2, float3 L3)
{
    float3 p0 = L0 - P;
    float3 p1 = L1 - P;
    float3 p2 = L2 - P;
    float3 p3 = L3 - P;

    float d0 = dot(p0, N);
    float d1 = dot(p1, N);
    float d2 = dot(p2, N);
    float d3 = dot(p3, N);

    int config = 0;
    if (d0 > 0.0) config += 1;
    if (d1 > 0.0) config += 2;
    if (d2 > 0.0) config += 4;
    if (d3 > 0.0) config += 8;

    if (config == 0)
        return 0.0;

    float3 v0 = p0, v1 = p1, v2 = p2, v3 = p3, v4 = p0;
    int n = 0;

    if (config == 1) { // p0
        n = 3;
        v1 = p0 + (d0 / (d0 - d1)) * (p1 - p0);
        v2 = p0 + (d0 / (d0 - d3)) * (p3 - p0);
    } else if (config == 2) { // p1
        n = 3;
        v0 = p1 + (d1 / (d1 - d0)) * (p0 - p1);
        v2 = p1 + (d1 / (d1 - d2)) * (p2 - p1);
    } else if (config == 3) { // p0, p1
        n = 4;
        v2 = p1 + (d1 / (d1 - d2)) * (p2 - p1);
        v3 = p0 + (d0 / (d0 - d3)) * (p3 - p0);
    } else if (config == 4) { // p2
        n = 3;
        v0 = p2 + (d2 / (d2 - d3)) * (p3 - p2);
        v1 = p2 + (d2 / (d2 - d1)) * (p1 - p2);
    } else if (config == 5) { // p0, p2 (saddle)
        n = 0;
    } else if (config == 6) { // p1, p2
        n = 4;
        v0 = p1 + (d1 / (d1 - d0)) * (p0 - p1);
        v3 = p2 + (d2 / (d2 - d3)) * (p3 - p2);
    } else if (config == 7) { // p0, p1, p2
        n = 5;
        v4 = p0 + (d0 / (d0 - d3)) * (p3 - p0);
        v3 = p2 + (d2 / (d2 - d3)) * (p3 - p2);
    } else if (config == 8) { // p3
        n = 3;
        v0 = p3 + (d3 / (d3 - d0)) * (p0 - p3);
        v1 = p3 + (d3 / (d3 - d2)) * (p2 - p3);
        v2 = p3;
    } else if (config == 9) { // p0, p3
        n = 4;
        v1 = p0 + (d0 / (d0 - d1)) * (p1 - p0);
        v2 = p3 + (d3 / (d3 - d2)) * (p2 - p3);
    } else if (config == 10) { // p1, p3 (saddle)
        n = 0;
    } else if (config == 11) { // p0, p1, p3
        n = 5;
        v4 = p3;
        v3 = p3 + (d3 / (d3 - d2)) * (p2 - p3);
        v2 = p1 + (d1 / (d1 - d2)) * (p2 - p1);
    } else if (config == 12) { // p2, p3
        n = 4;
        v1 = p2 + (d2 / (d2 - d1)) * (p1 - p2);
        v0 = p3 + (d3 / (d3 - d0)) * (p0 - p3);
    } else if (config == 13) { // p0, p2, p3
        n = 5;
        v4 = p3;
        v3 = p2;
        v2 = p2 + (d2 / (d2 - d1)) * (p1 - p2);
        v1 = p0 + (d0 / (d0 - d1)) * (p1 - p0);
    } else if (config == 14) { // p1, p2, p3
        n = 5;
        v4 = p3;
        v0 = p3 + (d3 / (d3 - d0)) * (p0 - p3);
        v1 = p1 + (d1 / (d1 - d0)) * (p0 - p1);
        v2 = p1;
        v3 = p2;
    } else if (config == 15) { // all 4
        n = 4;
    }

    if (n < 3)
        return 0.0;

    v0 = normalize(v0);
    v1 = normalize(v1);
    v2 = normalize(v2);
    float3 vecIrrad = IntegrateEdgeVec(v0, v1) + IntegrateEdgeVec(v1, v2);
    if (n == 3)
    {
        vecIrrad += IntegrateEdgeVec(v2, v0);
    }
    else if (n == 4)
    {
        v3 = normalize(v3);
        vecIrrad += IntegrateEdgeVec(v2, v3) + IntegrateEdgeVec(v3, v0);
    }
    else
    {
        v3 = normalize(v3);
        v4 = normalize(v4);
        vecIrrad += IntegrateEdgeVec(v2, v3) + IntegrateEdgeVec(v3, v4) + IntegrateEdgeVec(v4, v0);
    }

    return abs(dot(N, vecIrrad));
}

// GGX Microfacet Specular BRDF (isotropic, energy-conserving)
float3 EvalGGXSpecular(float3 N, float3 V, float3 L, float3 F0, float roughness)
{
    float NdotL = saturate(dot(N, L));
    float NdotV = max(1e-4, saturate(dot(N, V)));
    if (NdotL <= 0.0) return float3(0.0, 0.0, 0.0);

    float3 H = normalize(V + L);
    float NdotH = saturate(dot(N, H));
    float VdotH = saturate(dot(V, H));

    float a = max(0.04, roughness * roughness);
    float a2 = a * a;
    float denom = (NdotH * NdotH) * (a2 - 1.0) + 1.0;
    float D = a2 / max(1e-5, PI * denom * denom);

    float k = (roughness + 1.0);
    k = (k * k) * 0.125;
    float gv = NdotV / (NdotV * (1.0 - k) + k);
    float gl = NdotL / (NdotL * (1.0 - k) + k);
    float G = gv * gl;

    float3 F = F0 + (1.0 - F0) * pow(1.0 - VdotH, 5.0);
    return (D * G * F) / max(1e-4, 4.0 * NdotV * NdotL) * NdotL;
}

// ---------------------------------------------------------------------------
// Pixel Shader (compiled without ARK_VS_ONLY so VS $Globals stays strictly 2 vars!)
// ---------------------------------------------------------------------------
#ifndef ARK_VS_ONLY
float4 PSMain(PSIn i) : SV_Target
{
    float4 texSample = _MainTex.Sample(sampler_MainTex, i.uv);
    float4 baseCol = texSample * _Color;
    // Guard against zero-alpha vertex color on meshes without explicit color stream
    float3 vcol = (dot(i.vertColor.rgb, i.vertColor.rgb) < 1e-5) ? float3(1.0, 1.0, 1.0) : i.vertColor.rgb;
    baseCol.rgb *= vcol;

#ifdef _ALPHATEST_ON
    clip(baseCol.a - _Cutoff);
#endif

    // World normal (with optional normal map)
    float3 N = normalize(i.worldN);
#ifdef _NORMALMAP
    if (_BumpScale > 0.001)
    {
        float4 nRaw = _BumpMap.Sample(sampler_BumpMap, i.uv);
        // Handles both DXT5nm (x*w) and canonical decoded RGB normal maps (w=1)
        float2 nXY = (float2(nRaw.x * nRaw.w, nRaw.y) * 2.0 - 1.0) * _BumpScale;
        float nZ = sqrt(saturate(1.0 - dot(nXY, nXY)));
        float3 T = normalize(i.worldT);
        float3 B = normalize(i.worldB);
        N = normalize(T * nXY.x + B * nXY.y + N * nZ);
    }
#endif

    float3 V = normalize(_WorldSpaceCameraPos - i.worldPos);

    // Metallic & smoothness
    float metallic = saturate(_Metallic);
    float smoothness = saturate(_Glossiness);
#ifdef _METALLICGLOSSMAP
    float4 mg = _MetallicGlossMap.Sample(sampler_MetallicGlossMap, i.uv);
    metallic = mg.r;
    smoothness = saturate(mg.a * (_GlossMapScale > 0.001 ? _GlossMapScale : max(_Glossiness, 0.5)));
#endif
    float roughness = clamp(1.0 - smoothness, 0.08, 0.96);

    // Linear PBR base reflectance with hue-preserving soft highlight roll-off above 0.92 so
    // materials with albedo_gain > 1.0 never hard-clip individual RGB channels into neon hues!
    float bcMax = max(baseCol.r, max(baseCol.g, baseCol.b));
    float3 safeBase = (bcMax > 0.92)
        ? baseCol.rgb * ((0.92 + (bcMax - 0.92) / (1.0 + (bcMax - 0.92) * 12.5)) / max(bcMax, 1e-5))
        : baseCol.rgb;
    float3 albedoLin = SrgbToLinear(saturate(safeBase));
    float3 F0 = lerp(float3(0.04, 0.04, 0.04), albedoLin, metallic);
    float3 diffAlbedo = albedoLin * (1.0 - metallic);

    // 1. Trilight Hemisphere Ambient (Arknights up axis is -Z! Wait: camera is at -Z looking +Z)
    // Upward normal in Arknights world space is (0, 0, -1)!
    float upFactor = -N.z;
    float3 ambGamma = (upFactor >= 0.0)
        ? lerp(_ArkAmbientEquator.rgb, _ArkAmbientSky.rgb, upFactor)
        : lerp(_ArkAmbientEquator.rgb, _ArkAmbientGround.rgb, -upFactor);
    float3 ambLin = SrgbToLinear(max(ambGamma, 0.0));
    // Subtle directional hemisphere AO so vertical crevices read crisply
    float cavity = 0.86 + 0.14 * saturate(upFactor * 0.5 + 0.5);

    // Tier 2A: Real-Time GPU Grid Heightfield Contact AO + Macro Architectural AO
    // Slot [127] holds world-space heightmap metadata (zero extra $Globals variables!):
    //   _ArkLightPosRange[127]  = (minX, minY, invSpanX, invSpanY)
    //   _ArkLightColorType[127] = (baseLowlandZ, maxHeight, shadowTintR, shadowTintG)
    //   _ArkLightDirW[127]      = (shadowTintB, macroAoStrength, pcfRadiusPx, heightmapEnabled)
    //   _ArkLightUpH[127]       = (highlightMapEnabled, 0, 0, 0)
    //   _ArkAmbientSky.w        = shadowAmbientStrength
    //   _ArkAmbientEquator.w    = contactAoStrength
    //   _ArkAmbientGround.w     = localOccStrength
    float4 hmBounds = _ArkLightPosRange[ARK_META_SLOT];
    float4 hmMeta   = _ArkLightColorType[ARK_META_SLOT];
    float4 hmCtrl   = _ArkLightDirW[ARK_META_SLOT];
    float  hmEnabled = hmCtrl.w;
    float  hlEnabled = _ArkLightUpH[ARK_META_SLOT].x;

    // Native Torappu HighlightCamera dynamic illumination (_HGHighlightMap)
    float3 hlSample = float3(0.5, 0.5, 0.5);
    float  hlDirAtten = 1.0;
    if (hlEnabled > 0.5)
    {
        hlSample = _HGHighlightMap.Sample(sampler_HGHighlightMap, i.hlUV).rgb;
        hlDirAtten = saturate(hlSample.r + 0.5);
    }

    float heightAO = 1.0;
    if (hmEnabled > 0.5)
    {
        float2 hUV = (i.worldPos.xy - hmBounds.xy) * hmBounds.zw;
        if (hUV.x >= 0.0 && hUV.x <= 1.0 && hUV.y >= 0.0 && hUV.y <= 1.0)
        {
            float4 hm = _ArkHeightMap.Sample(sampler_ArkHeightMap, hUV);
            float curH = saturate((hmMeta.x - i.worldPos.z) / max(0.1, hmMeta.y));
            float dTight = max(0.0, hm.g - curH);
            float cAo = 1.0 - saturate(dTight * 5.2) * saturate(_ArkAmbientEquator.w);
            float dWide = max(0.0, hm.b - curH);
            float mAo = 1.0 - saturate(dWide * 2.6) * saturate(hmCtrl.y);
            float rawAo = clamp(cAo * mAo, 0.44, 1.0);
            heightAO = lerp(1.0, rawAo, saturate(0.65 + 0.35 * saturate(upFactor + 0.25)));
        }
    }
    // Transparent _ZWrite=0 surfaces (glass skylights, translucent ice/jade slabs) float above opaque
    // terrain and should not inherit deep opaque-basin contact occlusion.
    if (_Mode > 1.5)
    {
        heightAO = lerp(1.0, heightAO, 0.35);
    }

    // 2. Main Directional Key Light (Unity _WorldSpaceLightPos0 points toward the light)
    //    Tier 1: 9-tap soft PCF screen-space directional shadows + Arknights cool shadow ambient tint!
    //    CRITICAL: Skip screen-space shadow sampling on transparent (_Mode > 1.5, _ZWrite = 0)
    //    surfaces because _CameraDepthTexture holds opaque geometry behind them, not the glass pane!
    float dirShadow = 1.0;
#ifdef SHADOWS_SCREEN
    if (_Mode < 1.5)
    {
        float2 shUV = i.screenPos.xy / max(1e-5, i.screenPos.w);
        float pcfRad = hmCtrl.z;
        if (pcfRad > 0.05)
        {
            float2 px = max(float2(1e-5, 1e-5), _ScreenParams.zw - 1.0);
            float2 o = px * pcfRad;
            float s = _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV).r * 0.24;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2( o.x,  0.0)).r * 0.12;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2(-o.x,  0.0)).r * 0.12;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2( 0.0,  o.y)).r * 0.12;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2( 0.0, -o.y)).r * 0.12;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2( o.x,  o.y)).r * 0.07;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2(-o.x,  o.y)).r * 0.07;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2( o.x, -o.y)).r * 0.07;
            s += _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV + float2(-o.x, -o.y)).r * 0.07;
            dirShadow = s;
        }
        else
        {
            dirShadow = _ShadowMapTexture.Sample(sampler_ShadowMapTexture, shUV).r;
        }
        dirShadow = saturate(dirShadow);
    }
#endif

    float dirScale = (_ArkDirLightScale.x > 0.001) ? _ArkDirLightScale.x : 1.0;
    float specScale = (_ArkDirLightScale.y > 0.001) ? _ArkDirLightScale.y : 0.45;
    float3 dirColBase = SrgbToLinear(max(_LightColor0.rgb, 0.0)) * (dirScale * hlDirAtten);
    float dirPeakBase = max(dirColBase.r, max(dirColBase.g, dirColBase.b));

    // Apply shadow ambient darkening + cool shadow tint weighted by sun strength
    // (daylight scenes get crisp architectural shadows; dark night scenes stay untouched!)
    float3 shTint = float3(hmMeta.z, hmMeta.w, hmCtrl.x);
    float shTintSum = shTint.r + shTint.g + shTint.b;
    shTint = (shTintSum > 0.05) ? shTint : float3(0.78, 0.83, 0.96);
    float shFactor = (1.0 - dirShadow) * saturate(_ArkAmbientSky.w) * saturate(dirPeakBase * 1.4);
    float3 shadowAmbMult = lerp(float3(1.0, 1.0, 1.0), shTint * 0.45, shFactor);

    // Physically grounded Trilight Hemisphere IBL Reflection + Roughness-Attenuated Schlick Fresnel
    //   - Samples Sky / Equator / Ground hemisphere along Lagarde/Frostbite dominant reflection vector
    //     R_env = normalize(lerp(reflect(-V, N), N, roughness^2)) in Arknights -Z-up space so beveled
    //     ice blocks, crystal ridges, and curved metals catch crisp overhead sky vs horizon contrast.
    //   - Uses roughness-damped Schlick Fresnel (Pow4) + multi-scattering metallic energy conservation
    //     so matte stone/wood/snow stay 100% haze-free while glossy ice, glass, and semi-metallic/full
    //     metallic surfaces stay luminous and sculpted with crisp grazing sky-rim highlights.
    float NdotV = saturate(dot(N, V));
    float3 R = reflect(-V, N);
    float r2 = roughness * roughness;
    float3 R_env = normalize(lerp(R, N, r2));
    float reflUp = -R_env.z;
    float3 envGamma = (reflUp >= 0.0)
        ? lerp(_ArkAmbientEquator.rgb, _ArkAmbientSky.rgb, reflUp)
        : lerp(_ArkAmbientEquator.rgb, _ArkAmbientGround.rgb, -reflUp);
    float3 envLin = SrgbToLinear(max(envGamma, 0.0));
    envLin *= (1.0 + 0.38 * smoothness * smoothness * saturate(reflUp));

    if (dirPeakBase > 1e-4)
    {
        float3 LdirSky = normalize(_WorldSpaceLightPos0.xyz);
        float RdotL = saturate(dot(R_env, LdirSky));
        float sunHalo = pow(RdotL, lerp(5.0, 26.0, smoothness)) * smoothstep(0.18, 0.62, smoothness);
        envLin += dirColBase * (sunHalo * (0.12 + 0.26 * dirShadow));
    }

    float fresnel4 = pow(1.0 - NdotV, 4.0);
    float surfaceReduction = 1.0 / (r2 + 1.0);
    float oneMinusReflectivity = (1.0 - 0.04) * (1.0 - metallic);
    float grazingTerm = saturate(smoothness + (1.0 - oneMinusReflectivity));

    // Matte dielectrics (smoothness <= 0.16) suppress grazing lift cleanly via smoothstep;
    // glossy ice/glass/polished stone & metals receive full physical Schlick Fresnel sky reflection.
    float glossMask = smoothstep(0.16, 0.62, smoothness);
    float fresnelMask = saturate(lerp(glossMask, 0.25 + 0.75 * smoothness, metallic));
    float3 grazCol = F0 + max(float3(grazingTerm, grazingTerm, grazingTerm) - F0, 0.0) * fresnelMask;
    float3 F_env = lerp(F0, grazCol, fresnel4);

    // Multi-scattering metallic energy conservation (prevents dark charcoal drop on semi-metallic
    // slate/ice & steel) paired with Unity-grade Split-Sum dielectric IBL (matte damped so dark rock
    // & snow stay haze-free, glossy s >= 0.40 gets full physical sky reflection + subtle frost rim).
    float dielIBL = lerp(0.18, 1.0, smoothstep(0.14, 0.56, smoothness));
    float iblWeight = lerp(dielIBL, 0.90 + 0.20 * smoothness, metallic);
    float srEff = lerp(surfaceReduction, 0.86 + 0.14 * smoothness, metallic);
    float frostRim = pow(1.0 - NdotV, 2.5) * glossMask * (1.0 - metallic) * 0.085;
    float3 envSpec = F_env * (srEff * iblWeight) + float3(frostRim, frostRim, frostRim);

    // Specular sky reflection sees open zenith slightly more than cosine diffuse inside shadows
    float3 specShadowMult = lerp(float3(1.0, 1.0, 1.0), shadowAmbMult, 0.68);
    float diffAO = cavity * heightAO;
    float specAO = lerp(diffAO, saturate(diffAO + 0.24 * fresnel4 * smoothness), smoothness);
    float3 totalLin = diffAlbedo * ambLin * diffAO * shadowAmbMult
                    + envSpec * envLin * specAO * specShadowMult;

    // Physical dual-interface frosted glass / translucent jade / ice skylight scatter on transparent
    // surfaces (_Mode > 1.5), strictly gated by smoothness > 0.08 so matte smoke/shadow decals
    // stay 100% untouched, and tinted by _Color.rgb so MeshTileGraphic buildable highlights reinforce
    // the emerald tint instead of washing out with untinted sky scatter.
    if (_Mode > 1.5)
    {
        float glassMask = smoothstep(0.08, 0.28, smoothness);
        float darkTintWeight = 1.0 - saturate(dot(albedoLin, float3(0.30, 0.59, 0.11)) * 2.2) * 0.72;
        float transpScatter = glassMask * darkTintWeight * (1.0 - baseCol.a * 0.45) * (0.24 + 0.12 * smoothness) * (1.0 - metallic * 0.45);
        totalLin += envLin * SrgbToLinear(saturate(_Color.rgb)) * (transpScatter * specAO);
    }

    // Smoothness-aware direct GGX lift: preserves theme spec_scale on matte rock (1.0x) while
    // restoring crisp narrow sun/lamp glints on smooth ice, glass, and polished metal.
    float effSpecScale = specScale * (1.0 + 1.35 * smoothness * smoothness);

    float3 dirColLin = dirColBase * dirShadow;
    float dirPeak = max(dirColLin.r, max(dirColLin.g, dirColLin.b));
    if (dirPeak > 1e-4)
    {
        float3 Ldir = normalize(_WorldSpaceLightPos0.xyz);
        float NdotL = saturate(dot(N, Ldir));
        totalLin += diffAlbedo * dirColLin * NdotL;
        totalLin += EvalGGXSpecular(N, V, Ldir, F0, roughness) * dirColLin * effSpecScale;
    }

    // 3. Real-Time Local Lights (Area LTC + Point + Spot) — SINGLE PASS up to 127 lights (+ slot 127 heightmap meta)!
    int lightCount = min((int)_ArkLightCount, ARK_META_SLOT);
    float areaScale = (_ArkAreaScale > 0.001) ? _ArkAreaScale : 1.0;
    float pointScale = (_ArkPointScale > 0.001) ? _ArkPointScale : 1.0;
    float localOccStr = (hmEnabled > 0.5) ? saturate(_ArkAmbientGround.w) : 0.0;

    [loop]
    for (int li = 0; li < lightCount; ++li)
    {
        float4 posRng = _ArkLightPosRange[li];
        float4 colType = _ArkLightColorType[li];
        float3 lPos = posRng.xyz;
        float  lRange = max(0.1, posRng.w);
        float3 lCol = colType.rgb; // already linear * intensity
        float  lType = colType.w;

        if (lType > 2.5)
        {
            // ----- TYPE 3: ANALYTIC RECTANGLE AREA LIGHT (Exact Arvo / LTC Diffuse + Karis Specular) -----
            float4 dirW = _ArkLightDirW[li];
            float4 upH  = _ArkLightUpH[li];
            float3 lRight = dirW.xyz;
            float  halfW  = max(0.03, dirW.w);
            float3 lUp    = upH.xyz;
            float  halfH  = max(0.03, upH.w);
            // Unity LH basis: forward = cross(up, right) or cross(right, up)?
            // Verified: in LH X=(1,0,0), Y=(0,1,0), Z=(0,0,1); standard HLSL cross(X, Y) = (0,0,+1) = +Z!
            float3 lFwd = normalize(cross(lRight, lUp));

            float3 toP = i.worldPos - lPos;
            float frontDist = dot(toP, lFwd);
            // One-sided emission: Unity Area lights shine strictly in front of +Z face
            if (frontDist <= -0.02)
                continue;

            // Closest point on rectangle to shading point P (for accurate range culling & distance)
            float projR = clamp(dot(toP, lRight), -halfW, halfW);
            float projU = clamp(dot(toP, lUp),    -halfH, halfH);
            float3 closestP = lPos + lRight * projR + lUp * projU;
            float distSq = dot(i.worldPos - closestP, i.worldPos - closestP);
            // Localized unshadowed spatial window: keeps storefront/lamp pools crisp instead of
            // bleeding through unshadowed interior walls 12 tiles away!
            float maxDim = max(halfW, halfH) * 2.0;
            float effRange = min(lRange, clamp(maxDim * 2.8 + 3.2, 4.5, 11.5));
            float rangeSq = effRange * effRange;
            if (distSq >= rangeSq)
                continue;

            // Smooth distance locality falloff
            float ratio2 = distSq / rangeSq;
            float win = saturate(1.0 - ratio2);
            win *= win;

            // 4 corners of the rectangle light in world space
            float3 ex = lRight * halfW;
            float3 ey = lUp * halfH;
            float3 p0 = lPos - ex - ey;
            float3 p1 = lPos + ex - ey;
            float3 p2 = lPos + ex + ey;
            float3 p3 = lPos - ex + ey;

            // Exact horizon-clipped spherical polygon solid angle irradiance!
            float diffIrrad = EvalRectAreaDiffuse(i.worldPos, N, p0, p1, p2, p3);
            if (diffIrrad <= 1e-5)
                continue;

            // Soft front-hemisphere fade right across the light plane
            float frontFade = saturate((frontDist + 0.02) * 5.0);
            float localOcc = 1.0;
            if (localOccStr > 0.001)
            {
                float2 dXY = closestP.xy - i.worldPos.xy;
                if (dot(dXY, dXY) > 0.3025)
                {
                    float occ = 1.0;
                    [unroll]
                    for (int ms = 1; ms <= 5; ++ms)
                    {
                        float t = (float)ms * 0.1666667;
                        float3 sp = lerp(i.worldPos, closestP, t);
                        float2 muv = (sp.xy - hmBounds.xy) * hmBounds.zw;
                        if (muv.x > 0.0 && muv.x < 1.0 && muv.y > 0.0 && muv.y < 1.0)
                        {
                            float mapH = _ArkHeightMap.SampleLevel(sampler_ArkHeightMap, muv, 0).r;
                            float rayH = (hmMeta.x - sp.z) / max(0.1, hmMeta.y);
                            float pen = saturate((mapH - rayH - 0.035) * 14.0);
                            occ *= (1.0 - pen * 0.45);
                        }
                    }
                    localOcc = lerp(1.0, occ, localOccStr);
                }
            }
            float3 effCol = lCol * (win * frontFade * areaScale * localOcc);
            totalLin += diffAlbedo * effCol * diffIrrad;

            // Karis Representative-Point GGX Specular for Rectangle Area Light
            float RdotF = dot(R, lFwd);
            float3 specPt = closestP;
            if (abs(RdotF) > 1e-4)
            {
                float tPlane = dot(lPos - i.worldPos, lFwd) / RdotF;
                if (tPlane > 0.0)
                {
                    float3 hitP = i.worldPos + R * tPlane;
                    float3 hOff = hitP - lPos;
                    specPt = lPos + lRight * clamp(dot(hOff, lRight), -halfW, halfW)
                                  + lUp    * clamp(dot(hOff, lUp),    -halfH, halfH);
                }
            }
            float3 Lspec = specPt - i.worldPos;
            float sDist = max(0.15, length(Lspec));
            Lspec /= sDist;
            float areaNorm = saturate((halfW * halfH * 4.0) / (sDist * sDist + halfW * halfH * 4.0));
            totalLin += EvalGGXSpecular(N, V, Lspec, F0, roughness) * effCol * (areaNorm * effSpecScale * 0.65);
        }
        else
        {
            // ----- TYPE 2 (POINT) & TYPE 0 (SPOT) -----
            float3 toL = lPos - i.worldPos;
            float distSq = dot(toL, toL);
            float rangeSq = lRange * lRange;
            if (distSq >= rangeSq || distSq < 1e-6)
                continue;

            float dist = sqrt(distSq);
            float3 L = toL / dist;
            float NdotL = saturate(dot(N, L));
            if (NdotL <= 0.0)
                continue;

            // Physical inverse-square with smooth range window (Unity URP / Lightmapper curve)
            float ratio2 = distSq / rangeSq;
            float win = saturate(1.0 - ratio2 * ratio2);
            win *= win;
            float atten = win / (distSq + 0.12);

            if (lType < 1.5)
            {
                // Spot cone attenuation
                float4 dirCos = _ArkLightDirW[li];
                float  cosOuter = dirCos.w;
                float  cosInner = _ArkLightUpH[li].w;
                float  cd = dot(-L, dirCos.xyz);
                float  spotAtt = saturate((cd - cosOuter) / max(1e-4, cosInner - cosOuter));
                atten *= spotAtt * spotAtt;
                if (atten <= 1e-5)
                    continue;
            }

            float localOcc = 1.0;
            if (localOccStr > 0.001)
            {
                float2 dXY = lPos.xy - i.worldPos.xy;
                if (dot(dXY, dXY) > 0.3025)
                {
                    float occ = 1.0;
                    [unroll]
                    for (int ms = 1; ms <= 5; ++ms)
                    {
                        float t = (float)ms * 0.1666667;
                        float3 sp = lerp(i.worldPos, lPos, t);
                        float2 muv = (sp.xy - hmBounds.xy) * hmBounds.zw;
                        if (muv.x > 0.0 && muv.x < 1.0 && muv.y > 0.0 && muv.y < 1.0)
                        {
                            float mapH = _ArkHeightMap.SampleLevel(sampler_ArkHeightMap, muv, 0).r;
                            float rayH = (hmMeta.x - sp.z) / max(0.1, hmMeta.y);
                            float pen = saturate((mapH - rayH - 0.035) * 14.0);
                            occ *= (1.0 - pen * 0.45);
                        }
                    }
                    localOcc = lerp(1.0, occ, localOccStr);
                }
            }

            float3 effCol = lCol * (atten * pointScale * localOcc);
            totalLin += diffAlbedo * effCol * (NdotL * INV_PI);
            totalLin += EvalGGXSpecular(N, V, L, F0, roughness) * effCol * effSpecScale;
        }
    }

    // Explicit theme/creator exposure multiplier packed in _ArkDirLightScale.w (1.0 = canonical physical exposure)
    float exposure = (_ArkDirLightScale.w > 0.001) ? _ArkDirLightScale.w : 1.0;
    totalLin *= exposure;

    // Soft shoulder roll-off above knee so overlapping bright lights stay rich instead of flat clipping
    float knee = (_ArkDirLightScale.z > 0.001) ? _ArkDirLightScale.z : 1.05;
    float3 excess = max(totalLin - knee, 0.0);
    totalLin = min(totalLin, knee) + excess / (1.0 + excess * 0.85);

    // Output in Arknights Gamma space
    float3 outRgb = LinearToSrgb(saturate(totalLin));

    // Exact Torappu/Scene/StandardHighlight dynamic sight/neon spotlight modulation
    // (applied in Gamma space strictly BEFORE self-illumination _EMISSION!)
    if (hlEnabled > 0.5)
    {
        float3 hlMult = clamp(hlSample, 0.0, 0.5) * 2.0 + saturate(hlSample - 0.5) * 5.0;
        outRgb = saturate(outRgb * hlMult);
    }

#ifdef _EMISSION
    float3 emTex = _EmissionMap.Sample(sampler_EmissionMap, i.uv).rgb;
    float3 emVal = emTex * _EmissionColor.rgb;
    outRgb += emVal;
    float emPeak = max(emVal.r, max(emVal.g, emVal.b));
    float emBloom = saturate(emPeak - 0.35);
#else
    float emBloom = 0.0;
#endif

    // Arknights post-processing Bloom reads alpha channel on opaque surfaces (0 = no bloom, >0 = bloom)!
    // Preserve authentic _MainTex.a * _Color.a on transparent surfaces (_Mode == 2), matching official
    // Torappu/Scene/StandardBloomAndWaving, with subtle physical grazing Fresnel lift on glossy glass
    // (strictly preserving alpha == 0 transparent borders and avoiding muddy emission alpha inflation).
    float transpAlpha = saturate(baseCol.a + (1.0 - baseCol.a) * baseCol.a * fresnel4 * smoothness * 0.65);
    float outAlpha = (_Mode > 1.5) ? transpAlpha : emBloom;
    return float4(outRgb, outAlpha);
}
#endif
