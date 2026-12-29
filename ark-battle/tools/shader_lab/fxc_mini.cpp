// Minimal Win64 HLSL -> DXBC compiler & disassembler using official d3dcompiler_47.dll.
// Usage:
//   fxc_mini.exe compile <in.hlsl> <entry> <target:vs_4_0|ps_4_0|vs_5_0|ps_5_0> <out.dxbc> [DEF1=1 DEF2=1 ...]
//   fxc_mini.exe disasm  <in.dxbc>
#include <windows.h>
#include <d3dcompiler.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

using PFN_D3DCompile = HRESULT(WINAPI*)(
    LPCVOID pSrcData, SIZE_T SrcDataSize, LPCSTR pSourceName,
    const D3D_SHADER_MACRO* pDefines, ID3DInclude* pInclude,
    LPCSTR pEntrypoint, LPCSTR pTarget, UINT Flags1, UINT Flags2,
    ID3DBlob** ppCode, ID3DBlob** ppErrorMsgs);

using PFN_D3DDisassemble = HRESULT(WINAPI*)(
    LPCVOID pSrcData, SIZE_T SrcDataSize, UINT Flags,
    LPCSTR szComments, ID3DBlob** ppDisassembly);

static bool ReadWholeFile(const char* path, std::vector<char>& out) {
    std::ifstream f(path, std::ios::binary | std::ios::ate);
    if (!f) return false;
    auto sz = f.tellg();
    if (sz < 0) return false;
    out.resize(static_cast<size_t>(sz));
    f.seekg(0);
    return static_cast<bool>(f.read(out.data(), sz));
}

int main(int argc, char** argv) {
    if (argc < 3) {
        std::fprintf(stderr, "Usage: fxc_mini compile <hlsl> <entry> <target> <out.dxbc> [MACROS...] | disasm <dxbc>\n");
        return 2;
    }

    HMODULE dll = LoadLibraryA("d3dcompiler_47.dll");
    if (!dll) {
        std::fprintf(stderr, "Failed to load d3dcompiler_47.dll (err=%lu)\n", GetLastError());
        return 3;
    }

    if (std::strcmp(argv[1], "disasm") == 0) {
        auto fn = reinterpret_cast<PFN_D3DDisassemble>(GetProcAddress(dll, "D3DDisassemble"));
        if (!fn) return 4;
        std::vector<char> buf;
        if (!ReadWholeFile(argv[2], buf)) {
            std::fprintf(stderr, "Cannot read %s\n", argv[2]);
            return 5;
        }
        ID3DBlob* out = nullptr;
        HRESULT hr = fn(buf.data(), buf.size(), 0, nullptr, &out);
        if (FAILED(hr) || !out) {
            std::fprintf(stderr, "D3DDisassemble failed hr=0x%08lx\n", static_cast<unsigned long>(hr));
            return 6;
        }
        std::fwrite(out->GetBufferPointer(), 1, out->GetBufferSize(), stdout);
        out->Release();
        return 0;
    }

    if (std::strcmp(argv[1], "compile") == 0 && argc >= 6) {
        auto fn = reinterpret_cast<PFN_D3DCompile>(GetProcAddress(dll, "D3DCompile"));
        if (!fn) return 4;
        std::vector<char> src;
        if (!ReadWholeFile(argv[2], src)) {
            std::fprintf(stderr, "Cannot read %s\n", argv[2]);
            return 5;
        }

        std::vector<std::string> names, vals;
        for (int i = 6; i < argc; ++i) {
            std::string s(argv[i]);
            auto eq = s.find('=');
            if (eq == std::string::npos) {
                names.push_back(s);
                vals.push_back("1");
            } else {
                names.push_back(s.substr(0, eq));
                vals.push_back(s.substr(eq + 1));
            }
        }
        std::vector<D3D_SHADER_MACRO> macros;
        for (size_t i = 0; i < names.size(); ++i) {
            macros.push_back({names[i].c_str(), vals[i].c_str()});
        }
        macros.push_back({nullptr, nullptr});

        ID3DBlob* code = nullptr;
        ID3DBlob* errs = nullptr;
        UINT flags = D3DCOMPILE_OPTIMIZATION_LEVEL3;
        HRESULT hr = fn(src.data(), src.size(), argv[2], macros.data(),
                        D3D_COMPILE_STANDARD_FILE_INCLUDE, argv[3], argv[4],
                        flags, 0, &code, &errs);
        if (errs) {
            std::fwrite(errs->GetBufferPointer(), 1, errs->GetBufferSize(), stderr);
            errs->Release();
        }
        if (FAILED(hr) || !code) {
            std::fprintf(stderr, "D3DCompile failed hr=0x%08lx\n", static_cast<unsigned long>(hr));
            return 7;
        }

        std::ofstream out(argv[5], std::ios::binary);
        if (!out) {
            std::fprintf(stderr, "Cannot open output %s\n", argv[5]);
            code->Release();
            return 8;
        }
        out.write(static_cast<const char*>(code->GetBufferPointer()),
                  static_cast<std::streamsize>(code->GetBufferSize()));
        std::printf("OK %zu bytes -> %s\n", code->GetBufferSize(), argv[5]);
        code->Release();
        return 0;
    }

    std::fprintf(stderr, "Invalid args\n");
    return 2;
}
