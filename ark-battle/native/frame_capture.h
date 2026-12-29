#pragma once

#include "il2cpp.h"

#include <cstddef>
#include <filesystem>
#include <string>
#include <string_view>

namespace ark {

struct FrameCaptureResult {
    bool ok = false;
    int width = 0;
    int height = 0;
    std::size_t bytes_written = 0;
    std::string format;
    std::string method;  // "camera_render_rt" or "screen_capture_rt"
    std::string error;
};

// Synchronously renders and captures the live Unity scene on the active GPU (Direct3D11 /
// DXMT Metal / Vulkan / OpenGL) using cached RenderTexture & Texture2D buffers, encodes to
// JPEG/PNG via UnityEngine.ImageConversion, and atomically writes the raw bytes to output_path.
//
// Works on-demand inside Unity Update() (including -batchmode without -nographics, zero GUI
// window popups, zero TCP JSON base64 overhead).
//
// Parameters:
//   output_path:      Destination file path (.jpg / .png). Parent dirs are created if missing.
//   width, height:    Requested output dimensions; <= 0 auto-detects from Camera.main / Screen / 1280x720.
//   format:           "jpg" (or "jpeg") or "png" (case-insensitive; empty defaults to "jpg").
//   jpg_quality:      JPEG quality 1..100 (clamped; <= 0 defaults to 85).
//   include_ui:       true renders all active display-0 screen cameras sorted by depth (3D + HUD);
//                     false renders only 3D scene camera(s) up to Camera.main (clean map capture).
//   preferred_method: "auto" (camera_render_rt with screen_capture_rt fallback),
//                     "camera" / "camera_render_rt", or "screen" / "screen_capture_rt".
FrameCaptureResult CaptureLiveFrameToFile(
    il2cpp::Runtime& runtime,
    const std::filesystem::path& output_path,
    int width,
    int height,
    std::string_view format = "jpg",
    int jpg_quality = 85,
    bool include_ui = true,
    std::string_view preferred_method = "auto");

// Destroys & unroots cached RenderTexture / Texture2D handles cleanly before IL2CPP domain teardown.
void ShutdownFrameCapture(il2cpp::Runtime* runtime) noexcept;

}  // namespace ark
