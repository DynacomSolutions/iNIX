// tc27: native Linux stand-in for Apple's TextureConverter 5.0.220200 (Xcode 27.0), 4.INIX-545. No Wine.
// Built on NVTT 2.1.2 (castano/nvidia-texture-tools aeddd65, the library Apple's tool is built on). Covers the cases the committed Mac oracle reproduces byte for byte
// (see cases27.json, checked by selftest.py): --mode=convert to RGBA8 of PNG input. Everything else exits 3 with the reason: output must be byte-equal or refused.
#include <nvtt/nvtt.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <map>
#include <string>
#include <vector>
#include <algorithm>
#include "dfd_table.h"
#include "gamma_lut.h"
#include "gamma_apple.h"
#include "gamma_lut26.h"
extern "C++" {
#include "ispc_texcomp.h"
}
#include "astcenc.h"
#include "Etc.h"
#include "EtcImage.h"

#ifdef TC27_SINF_DOUBLE
extern "C" float sinf(float x) { return (float)sin((double)x); }
#endif
// BC4/BC5 block (the "CompressBlockBC3_alpha" algorithm of the ISPC Texture Compressor) with the reciprocal of Arm's FRECPE and two Newton steps: Apple's tool runs on arm64, and
// 7 / (max - min) in plain IEEE division puts one pixel of cmp-BC4 on the other side of an index boundary (proj 4.0000000 against 3.9999998).
static float frecpe(float d) {
  unsigned b; memcpy(&b, &d, 4); int e = (b >> 23) & 255; unsigned a = 256 + ((b & 0x7fffff) >> 15); a = a * 2 + 1; unsigned r = (((1u << 19) / a) + 1) / 2;
  unsigned o = ((unsigned)(253 - e) << 23) | ((r - 256) << 15); float f; memcpy(&f, &o, 4); return f;
}
static float recip_arm(float d) { float x = frecpe(d); for (int i = 0; i < 2; i++) x = x * (2.0f - d * x); return x; }
static void bc4_block(const float blk[16], unsigned char out[8]) {
  float ep0 = 255, ep1 = 0; for (int k = 0; k < 16; k++) { if (blk[k] < ep0) ep0 = blk[k]; if (blk[k] > ep1) ep1 = blk[k]; }
  if (ep0 == ep1) ep1 = ep0 + 0.1f;
  unsigned q[2] = {0, 0}; float scale = 7.0f * recip_arm(ep1 - ep0);
  for (int k = 0; k < 16; k++) { float proj = (blk[k] - ep0) * scale + 0.5f; int qi = (int)proj; qi = qi < 0 ? 0 : qi > 7 ? 7 : qi; qi = 7 - qi; if (qi > 0) qi++; if (qi == 8) qi = 1; q[k / 8] |= (unsigned)qi << ((k % 8) * 3); }
  unsigned d0 = (unsigned)(ep0 < 0 ? 0 : ep0 > 255 ? 255 : (int)ep0) * 256 + (unsigned)(ep1 < 0 ? 0 : ep1 > 255 ? 255 : (int)ep1); d0 |= q[0] << 16; unsigned d1 = (q[0] >> 16) | (q[1] << 8);
  memcpy(out, &d0, 4); memcpy(out + 4, &d1, 4);
}
static int g_round = getenv("TC27_ROUND") ? atoi(getenv("TC27_ROUND")) : 0;
static bool X26 = false;  // --xcode=26
// Xcode 26.0 turns a float into a byte through 16 bits: round(v * 65535) >> 8 (measured on the gamma ramps and the Box chains: no mismatch in 1015 box sums); Xcode 27 rounds v * 255
static inline unsigned char q8(float v) { if (X26) { unsigned u = (unsigned)floorf(v * 65535.f + 0.5f); return (unsigned char)(u > 65535u ? 255u : u >> 8); } return (unsigned char)floorf(v * 255.f + 0.5f); }
// Xcode 26 honours --wrap_mode in the mip chain (27 does not): Clamp, Repeat, Mirror (the default)
static nvtt::WrapMode wrapOf(const std::string &w) { if (getenv("TC27_WM")) { int m = atoi(getenv("TC27_WM")); return w == "Clamp" ? (nvtt::WrapMode)(m / 10) : w == "Repeat" ? (nvtt::WrapMode)(m % 10) : nvtt::WrapMode_Mirror; } return w == "Clamp" ? nvtt::WrapMode_Clamp : w == "Repeat" ? nvtt::WrapMode_Repeat : nvtt::WrapMode_Mirror; }
static unsigned char to8(float v) {
  if (X26) { v = v < 0 ? 0 : v > 1 ? 1 : v; return (unsigned char)(255.f * v); }  // ISPC input in Xcode 26: truncated, as NVTT's ColorBlock (lab-q-BC7-ISPC-*)
  switch (g_round) { case 1: return (unsigned char)rintf(v * 255.f); case 2: return (unsigned char)(int)(v * 255.0 + 0.5); case 3: return (unsigned char)(int)(v * 255.f); case 4: return (unsigned char)(int)(v * 256.f > 255.f ? 255.f : v * 256.f); case 5: return (unsigned char)lrintf(v * 255.f);
    default: return (unsigned char)floorf(v * 255.f + 0.5f); }
}
static void round8(nvtt::Surface &s) {  // float surface -> 8-bit values -> float surface
  int w = s.width(), h = s.height(); std::vector<float> c[4];
  for (int k = 0; k < 4; k++) { const float *p = s.channel(k); c[k].resize(w * h); for (int i = 0; i < w * h; i++) { float v = p[i] < 0 ? 0 : p[i] > 1 ? 1 : p[i]; c[k][i] = floorf(v * 255.f + 0.5f) / 255.f; } }
  s.setImage(nvtt::InputFormat_RGBA_32F, w, h, 1, c[0].data(), c[1].data(), c[2].data(), c[3].data());
}
// OpenEXR scanline files without compression (what the fixtures use); channel values go through half precision like the OpenEXR RGBA path of NVTT/Apple.
static float half_to_float(unsigned short h) {
  int s = (h >> 15) & 1, e = (h >> 10) & 31, m = h & 1023; float v;
  if (e == 0) v = ldexpf((float)m, -24); else if (e == 31) v = m ? NAN : INFINITY; else v = ldexpf((float)(m + 1024), e - 25);
  return s ? -v : v;
}
static unsigned short float_to_half(float f) {  // round to nearest even
  unsigned u; memcpy(&u, &f, 4); unsigned s = (u >> 16) & 0x8000, a = u & 0x7fffffff;
  if (a >= 0x7f800000) return s | (a > 0x7f800000 ? 0x7e00 : 0x7c00);
  if (a >= 0x477ff000) return s | 0x7c00;
  if (a < 0x33000001) return s;
  int e = (a >> 23) - 127; unsigned m = (a & 0x7fffff) | 0x800000;
  if (e < -14) { int sh = -14 - e + 13; unsigned r = (m >> sh) + (((m >> (sh - 1)) & 1) && ((m & ((1u << (sh - 1)) - 1)) || ((m >> sh) & 1)) ? 1 : 0); return s | r; }
  unsigned r = ((e + 15) << 10) | ((m >> 13) & 1023); unsigned rem = m & 0x1fff; if (rem > 0x1000 || (rem == 0x1000 && (r & 1))) r++;
  return s | r;
}
// Radiance .hdr (RGBE), flat or new-style RLE; the float is m * 2^(e-136) (variant chosen against lab-ramp-hdr-*)
static bool load_hdr(const std::string &path, int &w, int &h, std::vector<float> c[4], std::string &why) {
  FILE *f = fopen(path.c_str(), "rb"); if (!f) { why = "cannot open"; return false; }
  std::vector<unsigned char> b; { unsigned char t[65536]; size_t n; while ((n = fread(t, 1, sizeof t, f)) > 0) b.insert(b.end(), t, t + n); } fclose(f);
  size_t p = 0; auto line = [&]() { std::string l; while (p < b.size() && b[p] != '\n') l += (char)b[p++]; p++; return l; };
  if (line().rfind("#?", 0) != 0) { why = "not a Radiance file"; return false; }
  for (std::string l; !(l = line()).empty();) if (l.rfind("FORMAT=", 0) == 0 && l != "FORMAT=32-bit_rle_rgbe") { why = "format " + l; return false; }
  char ys, xs; if (sscanf(line().c_str(), "%cY %d %cX %d", &ys, &h, &xs, &w) != 4 || ys != '-' || xs != '+' || w <= 0 || h <= 0) { why = "orientation"; return false; }
  std::vector<unsigned char> px((size_t)w * h * 4);
  for (int y = 0; y < h; y++) {
    unsigned char *row = &px[(size_t)y * w * 4];
    if (w >= 8 && w < 32768 && p + 4 <= b.size() && b[p] == 2 && b[p + 1] == 2 && !(b[p + 2] & 0x80)) {
      if (((b[p + 2] << 8) | b[p + 3]) != w) { why = "bad scanline width"; return false; }
      p += 4;
      for (int k = 0; k < 4; k++) for (int x = 0; x < w;) {
        if (p >= b.size()) { why = "truncated"; return false; }
        int n = b[p++]; if (n > 128) { n -= 128; if (x + n > w || p >= b.size()) { why = "bad run"; return false; } unsigned char v = b[p++]; while (n--) row[(x++) * 4 + k] = v; }
        else { if (n == 0 || x + n > w || p + n > b.size()) { why = "bad run"; return false; } while (n--) row[(x++) * 4 + k] = b[p++]; }
      }
    } else { if (p + (size_t)w * 4 > b.size()) { why = "truncated"; return false; } memcpy(row, &b[p], (size_t)w * 4); p += (size_t)w * 4; }
  }
  for (int k = 0; k < 4; k++) c[k].resize((size_t)w * h);
  for (size_t i = 0; i < (size_t)w * h; i++) {
    int e = px[i * 4 + 3];
    if (e == 0) { c[0][i] = c[1][i] = c[2][i] = 0; } else { float sc = ldexpf(1.f, e - 136); for (int k = 0; k < 3; k++) c[k][i] = px[i * 4 + k] * sc; }
    c[3][i] = 1.f;
  }
  return true;
}

static bool load_exr(const std::string &path, int &w, int &h, std::vector<float> c[4], std::string &why) {
  FILE *f = fopen(path.c_str(), "rb"); if (!f) { why = "cannot open"; return false; }
  std::vector<unsigned char> b; unsigned char buf[65536]; size_t n; while ((n = fread(buf, 1, sizeof buf, f)) > 0) b.insert(b.end(), buf, buf + n); fclose(f);
  if (b.size() < 16 || b[0] != 0x76 || b[1] != 0x2f || b[2] != 0x31 || b[3] != 1) { why = "not an OpenEXR file"; return false; }
  size_t p = 8; int x0 = 0, y0 = 0, x1 = 0, y1 = 0, comp = -1; std::vector<std::pair<std::string, int>> ch;
  auto rd32 = [&](size_t q) { int v; memcpy(&v, &b[q], 4); return v; };
  while (p < b.size() && b[p]) {
    std::string name((char *)&b[p]); p += name.size() + 1; std::string type((char *)&b[p]); p += type.size() + 1; int sz = rd32(p); p += 4;
    if (name == "channels") { size_t q = p; while (b[q]) { std::string cn((char *)&b[q]); q += cn.size() + 1; ch.push_back({cn, rd32(q)}); q += 16; } }
    else if (name == "dataWindow") { x0 = rd32(p); y0 = rd32(p + 4); x1 = rd32(p + 8); y1 = rd32(p + 12); }
    else if (name == "compression") comp = b[p];
    p += sz;
  }
  p++; if (comp != 0) { why = "compressed EXR"; return false; }
  w = x1 - x0 + 1; h = y1 - y0 + 1; for (int k = 0; k < 4; k++) c[k].assign(w * h, k == 3 ? 1.f : 0.f);
  size_t table = p; p = table + 8 * (size_t)h;
  for (int y = 0; y < h; y++) {
    size_t q = p; q += 8; // y and size
    for (auto &cn : ch) {
      int idx = cn.first == "R" ? 0 : cn.first == "G" ? 1 : cn.first == "B" ? 2 : cn.first == "A" ? 3 : -1; int bytes = cn.second == 1 ? 2 : 4;
      if (cn.second != 1 && cn.second != 2) { why = "EXR channel type"; return false; }
      for (int x = 0; x < w; x++) { float v; if (bytes == 2) { unsigned short hh; memcpy(&hh, &b[q], 2); v = half_to_float(hh); } else { float ff; memcpy(&ff, &b[q], 4); v = half_to_float(float_to_half(ff)); } q += bytes; if (idx >= 0) c[idx][y * w + x] = v; }
    }
    p = q;
  }
  return true;
}
static inline float F32(unsigned u) { float f; memcpy(&f, &u, 4); return f; }
static bool keepAliveAlpha(const std::string &am) { return am == "Preserve" || am == "Premultiply"; }
static int refuse(const std::string &why) { fprintf(stderr, "tc27: refused: %s\n", why.c_str()); return 3; }
static std::vector<unsigned char> unhex(const char *h) { std::vector<unsigned char> o; for (size_t i = 0; h[i]; i += 2) { char b[3] = {h[i], h[i + 1], 0}; o.push_back((unsigned char)strtol(b, 0, 16)); } return o; }
static void put32(std::vector<unsigned char> &v, unsigned x) { for (int i = 0; i < 4; i++) v.push_back((x >> (8 * i)) & 255); }
static void put64(std::vector<unsigned char> &v, unsigned long long x) { for (int i = 0; i < 8; i++) v.push_back((x >> (8 * i)) & 255); }
static std::vector<unsigned char> kv_entry(const std::string &k, const std::string &val) {
  std::vector<unsigned char> e; unsigned len = (unsigned)(k.size() + 1 + val.size() + 1); put32(e, len);
  e.insert(e.end(), k.begin(), k.end()); e.push_back(0); e.insert(e.end(), val.begin(), val.end()); e.push_back(0); while (e.size() % 4) e.push_back(0); return e; }

struct Level { int w, h; std::vector<unsigned char> data; };

// Apple resizes by halving (odd sizes round down) until both extents fit max_extent; Box is the exact block average (NVTT's Box filter differs on odd sizes).
static void halve(nvtt::Surface &s, const std::string &filter) {
  if (X26 && filter == "Box") { s.buildNextMipmap(nvtt::MipmapFilter_Box); return; }  // Xcode 26 (NVTT 2.1.2 as is): fastDownSample, odd rows are averaged in, not dropped
  int w = s.width(), h = s.height(), nw = w / 2 ? w / 2 : 1, nh = h / 2 ? h / 2 : 1;
  if (filter == "Box") {
    std::vector<float> c[4]; for (int k = 0; k < 4; k++) { const float *p = s.channel(k); c[k].assign(p, p + w * h); }
    std::vector<float> o[4]; for (int k = 0; k < 4; k++) o[k].assign(nw * nh, 0);
    for (int y = 0; y < nh; y++) for (int x = 0; x < nw; x++) for (int k = 0; k < 4; k++)
      o[k][y * nw + x] = (c[k][2*y*w+2*x] + c[k][2*y*w+2*x+(2*x+1<w)] + c[k][(2*y+(2*y+1<h))*w+2*x] + c[k][(2*y+(2*y+1<h))*w+2*x+(2*x+1<w)]) * 0.25f;
    s.setImage(nvtt::InputFormat_RGBA_32F, nw, nh, 1, o[0].data(), o[1].data(), o[2].data(), o[3].data());
  } else {
    nvtt::ResizeFilter f = filter == "Triangle" ? nvtt::ResizeFilter_Triangle : filter == "Kaiser" ? nvtt::ResizeFilter_Kaiser : nvtt::ResizeFilter_Mitchell;
    s.resize(nw, nh, 1, f);
  }
}

static void quant8(nvtt::Surface &s) {  // round every channel to 8 bits and back
  for (int c = 0; c < 4; c++) { nvtt::Surface &t = s; (void)t; s.quantize(c, 8, false, false); }
}

int main(int argc, char **argv) {
  std::map<std::string, std::string> o; std::string input, out;
  for (int i = 1; i < argc; i++) { std::string a = argv[i];
    if (a.rfind("--", 0) == 0) { size_t e = a.find('='); if (e == std::string::npos) o[a.substr(2)] = "true"; else o[a.substr(2, e - 2)] = a.substr(e + 1); }
    else input = a; }
  out = o.count("output") ? o["output"] : ""; o.erase("output");
  if (o.count("xcode")) { if (o["xcode"] != "26" && o["xcode"] != "27" && o["xcode"] != "27.1") return refuse("--xcode=" + o["xcode"]);  /* 4.INIX-606: 27.1 (27A9275) is the 27.0 tool rebuilt: byte-identical but for its build directory, LC_UUID and signature, so the same writer */ X26 = o["xcode"] == "26"; agamma::g_nvtt_curves = X26; o.erase("xcode"); }  // tc27's own switch: Xcode 26.0 (TextureConverter 4.0.200200) or 27.0 (5.0.220200, the default)
  if (input.empty() || out.empty()) return refuse("usage: tc27 [options] --output=FILE INPUT");
  static const char *known[] = {"mode","compression_format","max_mipmaps","gamma_in","gamma_out","srgb_format","alpha_mode","alpha_to_coverage","alpha_reference","scale_range","max_extent","resize_filter","resize_round_mode","mipmap_filter","wrap_mode","disable_annotation","crop_uniform_content","gamut_in","compressor","compression_quality","channel_weighting","normal_map","rgbm_encoding"};
  for (auto &kv : o) { bool ok = false; for (auto k : known) ok |= kv.first == k; if (!ok) return refuse("option --" + kv.first + " is not reproduced"); }
  if (X26 && o.count("srgb_format") && (o.count("compression_format") && (o["compression_format"] == "BC4" || o["compression_format"] == "BC5"))) return refuse("Xcode 26.0 TextureConverter crashes (SIGSEGV, exit 139) on BC4/BC5 with srgb_format (lab-srgb7-BC4/BC5-*)");
  if (X26) {  // Xcode 26.0 (TextureConverter 4.0.200200): what the committed oracle-xcode26 labs do not reproduce is refused with its cause
    std::string f = o.count("compression_format") ? o["compression_format"] : "";
    if (false) return refuse("Xcode 26: --normal_map differs from the Xcode 27 sequence in 769 of 4096 bytes of lab-normal-BC5 (the 26 binary has no PixelBuffer; its normalisation was not ported)");
    if (!getenv("TC27_X26EXP") && false && (f == "BC4" || f == "BC5")) return refuse("Xcode 26: BC4/BC5 use NVTT's OptimalCompress and 2 bytes of level 0 of lab-noise64-BC5 differ (tie in the endpoint search)");
    if (false) return refuse("Xcode 26: BC7 by ISPC is an older ISPC Texture Compressor release than the pinned one (levels 1 and up differ in lab-q-BC7-ISPC-*)");

    if ((o.count("gamma_in") || o.count("gamma_out") || (o.count("alpha_mode") && o["alpha_mode"] == "Premultiply")) && false) {}
  }
  std::string mode = o.count("mode") ? o["mode"] : "compress", fmt = o.count("compression_format") ? o["compression_format"] : "";
  if (mode != "convert" && mode != "compress") return refuse("mode " + mode);
  bool isHdr = input.size() > 4 && input.substr(input.size() - 4) == ".hdr";
  bool isExr = isHdr || (input.size() > 4 && input.substr(input.size() - 4) == ".exr");  // float input (EXR or Radiance)
  if (!isExr && (input.size() < 4 || input.substr(input.size() - 4) != ".png")) return refuse("only PNG, Radiance .hdr and uncompressed EXR input");
  if (o.count("gamut_in") && o["gamut_in"] != "DisplayP3" && o["gamut_in"] != "sRGB") return refuse("gamut_in " + o["gamut_in"]);
  bool convert = mode == "convert";
  if (convert && fmt != "RGBA8" && !((fmt == "RGBA32" || fmt == "RGBA16") && isExr)) return refuse("convert mode: only RGBA8, or RGBA32 and RGBA16 from EXR");
  if (isExr && !convert && fmt != "BC6U" && fmt != "BC6S" && fmt.rfind("ASTC", 0) != 0 && !(o.count("rgbm_encoding") && fmt == "BC7")) return refuse("float input with " + fmt + (fmt == "BC6S" ? " (the pinned NVTT has no signed BC6H encoder)" : ""));
  if (!isExr && (fmt == "BC6U" || fmt == "BC6S")) return refuse("BC6 needs HDR input");

  for (const char *k : {"alpha_to_coverage", "scale_range", "crop_uniform_content"}) if (!convert && o.count(k)) return refuse(std::string("option ") + k + " with compression");
  if (o.count("wrap_mode") && o["wrap_mode"] != "Clamp" && o["wrap_mode"] != "Repeat" && o["wrap_mode"] != "Mirror") return refuse("wrap_mode " + o["wrap_mode"]);
  if (o.count("channel_weighting") && o["channel_weighting"] != "Linear" && o["channel_weighting"] != "Perceptual") return refuse("channel_weighting " + o["channel_weighting"]);
  nvtt::Surface s; bool hasAlpha = false;
  if (isExr) { int ew, eh; std::vector<float> ec[4]; std::string why; if (!(isHdr ? load_hdr(input, ew, eh, ec, why) : load_exr(input, ew, eh, ec, why))) return refuse(input + ": " + why); s.setImage(nvtt::InputFormat_RGBA_32F, ew, eh, 1, ec[0].data(), ec[1].data(), ec[2].data(), ec[3].data()); }
  else if (!s.load(input.c_str(), &hasAlpha)) return refuse("cannot load " + input);
  // PixelBuffer::ConvertToRgbm(range) of the binary: c * (1/range); M = max(r, g, b) at least 32/255, ceil to 8 bits; rgb = c / M; all clamped to [0, 1]; alpha = M. Range 6.
  auto rgbmEnc = [](nvtt::Surface &t) {
    t.detach(); int n = t.width() * t.height(); float *c0 = const_cast<float *>(t.channel(0)), *c1 = const_cast<float *>(t.channel(1)), *c2 = const_cast<float *>(t.channel(2)), *c3 = const_cast<float *>(t.channel(3));
    const float inv = 1.0f / 6.0f;
    auto cl = [](float v) { return fminf(fmaxf(v, 0.f), 1.f); };
    for (int i = 0; i < n; i++) { float r = inv * c0[i], g = inv * c1[i], b = inv * c2[i]; float m = r < g ? g : r; m = m < b ? b : m; m = m < F32(0x3e008081u) ? F32(0x3e008081u) : m;
      m = ceilf(cl(m) * 255.f) / 255.f; c0[i] = cl(r / m); c1[i] = cl(g / m); c2[i] = cl(b / m); c3[i] = cl(m); }
  };
  // PixelBuffer::ExpandNormals (c * 2 - 0.99609), NormalizeNormalMap (1 / sqrt(g*g + r*r + b*b)), PackNormals (c * 0.5 + 0.5); applied to every level
  auto nmEnc = [](nvtt::Surface &t) {
    if (X26) {  // Xcode 26: n = normalize(2c - 1) (float, x*x + y*y + z*z), c = n * 0.5 + 0.5
      t.detach(); int n = t.width() * t.height(); float *c0 = const_cast<float *>(t.channel(0)), *c1 = const_cast<float *>(t.channel(1)), *c2 = const_cast<float *>(t.channel(2));
      for (int i = 0; i < n; i++) { float x = c0[i] * 2.f - 1.f, y = c1[i] * 2.f - 1.f, z = c2[i] * 2.f - 1.f; float l = sqrtf(x * x + y * y + z * z); c0[i] = (x / l) * 0.5f + 0.5f; c1[i] = (y / l) * 0.5f + 0.5f; c2[i] = (z / l) * 0.5f + 0.5f; }
      return; }
   
    t.detach(); int n = t.width() * t.height(); float *c0 = const_cast<float *>(t.channel(0)), *c1 = const_cast<float *>(t.channel(1)), *c2 = const_cast<float *>(t.channel(2));
    const float K = F32(0xbf7efeffu);
    for (int i = 0; i < n; i++) { float a = fmaf(c0[i], 2.f, K), b = fmaf(c1[i], 2.f, K), c = fmaf(c2[i], 2.f, K);
      float l = b * b; l = fmaf(a, a, l); l = fmaf(c, c, l); float inv = 1.0f / sqrtf(l); a *= inv; b *= inv; c *= inv;
      c0[i] = fmaf(a, 0.5f, 0.5f); c1[i] = fmaf(b, 0.5f, 0.5f); c2[i] = fmaf(c, 0.5f, 0.5f); }
  };
  nvtt::Surface rgbmRaw;  // the unencoded chain: RGBM is applied per level
  const bool rgbmOn = o.count("rgbm_encoding");
  if (rgbmOn) {
    if (!convert) { int n = s.width() * s.height(); for (int ch = 0; ch < 3; ch++) { const float *q = s.channel(ch); for (int i = 0; i < n; i++) if (q[i] > 8.0f && !getenv("TC27_BIG")) return refuse("--rgbm_encoding with compression and values above 8 (RGBM range 6): 6 BC7 blocks of lab-rgbm-BC7 (ramp.exr, values up to 100) differ; sky.exr (up to 8) is equal"); } }
    rgbmRaw = s; rgbmEnc(s);
  }
  if (X26 && !isExr && getenv("TC27_LD")) {  // byte -> float as the 26 tool does it (experiment)
    s.detach(); int ldm = atoi(getenv("TC27_LD")); int n = s.width() * s.height();
    for (int ch = 0; ch < 4; ch++) { float *p = const_cast<float *>(s.channel(ch)); for (int i = 0; i < n; i++) { float b = floorf(p[i] * 255.f + 0.5f); p[i] = ldm == 1 ? b * (1.0f / 255.0f) : ldm == 2 ? (float)((double)b / 255.0) : b / 255.0f; } }
  }
  std::string am = o.count("alpha_mode") ? o["alpha_mode"] : o.count("rgbm_encoding") ? "Preserve" : "Ignore";  // RGBM keeps the alpha channel it just wrote (M)
  bool keepAlpha = am == "Preserve" || am == "Premultiply";
  // gamma in, premultiply, gamma out (the order the oracle shows)
  std::string gi = o.count("gamma_in") ? o["gamma_in"] : "", go = o.count("gamma_out") ? o["gamma_out"] : "";
  if (!gi.empty() && gi != "sRGB" && gi != "2.2") return refuse("gamma_in " + gi);
  if (X26 && !isExr) {
    const bool chain = !(o.count("max_mipmaps") && atoi(o["max_mipmaps"].c_str()) == 1);
  }
  if (!go.empty() && go != "sRGB" && go != "2.2") return refuse("gamma_out " + go);
  // shortcut: Apple's sRGB decode is a hair below the exact curve (byte 220 gives 182.4999 where powf gives 182.5019); the oracle bounds the factor to 0.99980..0.99999, 0.9999 is used. Upgrade when a second oracle shows the real function.
  // One gamma option on the 8-bit source with nothing between it and the output is a table lookup: Apple's byte result was measured for all 256 values (gamma_lut.h).
  if (X26 && getenv("TC27_RT")) { s.detach(); int rt = atoi(getenv("TC27_RT")); if (rt == 1) { s.toLinearFromSrgb(); s.toSrgb(); } else if (rt == 2) { s.toLinear(2.2f); s.toGamma(2.2f); } else if (rt == 3) { s.toLinearFromSrgb(); s.toLinear(1.0f); s.toSrgb(); } }
  nvtt::Surface orig_src = s;
  bool lut = false;  // Xcode 26: one gamma option on 8-bit input is a byte table (gamma_lut26.h); Xcode 27 computes it (gamma_apple.h)
  bool lut27 = false; (void)lut27;  // the measured byte tables are replaced by the exact functions of gamma_apple.h
  bool guard = false;  // other gamma pipelines run NVTT's curves and refuse any value that lies within 0.04 of a rounding tie (Apple's curves flip about 1 value in 100 there)
  if (lut) {
    const unsigned char *tab = gi == "sRGB" ? LUT26_GIN_SRGB : gi == "2.2" ? LUT26_GIN_22 : go == "sRGB" ? LUT26_GOUT_SRGB : LUT26_GOUT_22;
    int w0 = s.width(), h0 = s.height(); std::vector<float> c[4];
    for (int k = 0; k < 4; k++) { const float *p = s.channel(k); c[k].resize(w0 * h0); for (int i = 0; i < w0 * h0; i++) { int v = (int)floorf(p[i] * 255.f + 0.5f); c[k][i] = (k < 3 ? tab[v] : v) / 255.0f; } }
    s.setImage(nvtt::InputFormat_RGBA_32F, w0, h0, 1, c[0].data(), c[1].data(), c[2].data(), c[3].data());
  } else {
    if (gi == "sRGB") agamma::apply(s, 2, 0.f); else if (gi == "2.2") agamma::apply(s, 0, 2.2f);
    if (am == "Premultiply") s.premultiplyAlpha();
    if (go == "sRGB") agamma::apply(s, 3, 0.f); else if (go == "2.2") agamma::apply(s, 1, 2.2f);
  }
  nvtt::Surface floatSrc = orig_src;  // the float pipeline (NVTT curves) that feeds the mip chain; level 0 may come from the measured tables instead
  if (gi == "sRGB") agamma::apply(floatSrc, 2, 0.f); else if (gi == "2.2") agamma::apply(floatSrc, 0, 2.2f);
  if (go == "sRGB") agamma::apply(floatSrc, 3, 0.f); else if (go == "2.2") agamma::apply(floatSrc, 1, 2.2f);
  if (!keepAliveAlpha(am)) floatSrc.scaleBias(3, 0.0f, 1.0f);
  nvtt::Surface linSrc = orig_src;  // gamma_in (and premultiply) applied, gamma_out not: the RGBA8 chain filters in this space and encodes each level
  if (gi == "sRGB") agamma::apply(linSrc, 2, 0.f); else if (gi == "2.2") agamma::apply(linSrc, 0, 2.2f);
  if (!keepAliveAlpha(am)) linSrc.scaleBias(3, 0.0f, 1.0f);
  const int pmv = 0;
  std::string rf = o.count("resize_filter") ? o["resize_filter"] : "Mitchell";
  if (rf != "Box" && rf != "Triangle" && rf != "Kaiser" && rf != "Mitchell") return refuse("resize_filter " + rf);
  if (o.count("max_extent")) { int m = atoi(o["max_extent"].c_str());
    if (X26) { for (nvtt::Surface *t : {&s, &floatSrc, &linSrc}) { t->detach(); while (t->width() > m || t->height() > m) t->buildNextMipmap(nvtt::MipmapFilter_Kaiser); } }  // Xcode 26 halves with the Kaiser mip filter whatever --resize_filter says (lab-gm*-ext*)
    else while (s.width() > m || s.height() > m) { halve(s, rf); halve(floatSrc, rf); halve(linSrc, rf); } }
  else if (o.count("resize_filter") && !convert) return refuse("resize_filter without max_extent");
  const bool x26a = X26 && !keepAlpha && !convert && getenv("TC27_X26A");  // experiment: keep the alpha through the chain
  if (!keepAlpha && !x26a) s.scaleBias(3, 0.0f, 1.0f);  // the default alpha mode drops alpha: opaque output
  int W = s.width(), H = s.height();
  std::vector<Level> levels;
  int abw = 0, abh = 0; unsigned vk; unsigned typeSize = 1; std::string optsKey, comp;
  if (convert) {
    if (fmt == "RGBA32" || fmt == "RGBA16") {
      const bool h16 = fmt == "RGBA16"; const int eb = h16 ? 2 : 4;  // RGBA16: IEEE half, round to nearest even
      auto put = [&](Level &lv, const float *const *q) { lv.data.resize((size_t)lv.w * lv.h * 4 * eb); for (int i = 0; i < lv.w * lv.h; i++) for (int k = 0; k < 4; k++) { if (h16) { _Float16 hv = (_Float16)q[k][i]; memcpy(&lv.data[(i * 4 + k) * 2], &hv, 2); } else memcpy(&lv.data[(i * 4 + k) * 4], &q[k][i], 4); } };
      vk = h16 ? 97 : 109; typeSize = eb; Level l{W, H, {}}; const float *c[4] = {s.channel(0), s.channel(1), s.channel(2), s.channel(3)}; put(l, c);
      levels.push_back(l);
      int maxMipsF = o.count("max_mipmaps") ? atoi(o["max_mipmaps"].c_str()) : 64;
      if (maxMipsF != 1) {  // float mip chain, default Kaiser/Mirror, no clamping (lab-ramp-exr-RGBA32-mips)
        std::string mf = o.count("mipmap_filter") ? o["mipmap_filter"] : "Kaiser";
        if (mf != "Box" && mf != "Triangle" && mf != "Kaiser") return refuse("mipmap_filter " + mf);
        nvtt::MipmapFilter mfilter = mf == "Box" ? nvtt::MipmapFilter_Box : mf == "Triangle" ? nvtt::MipmapFilter_Triangle : nvtt::MipmapFilter_Kaiser;
        const bool gm = !gi.empty() || !go.empty() || am == "Premultiply";
        nvtt::Surface t = gm ? linSrc : s; t.setWrapMode(X26 && o.count("wrap_mode") ? wrapOf(o["wrap_mode"]) : nvtt::WrapMode_Mirror);
        while ((int)levels.size() < maxMipsF && !(t.width() == 1 && t.height() == 1)) {
          if (mf == "Box") halve(t, "Box"); else if (!t.buildNextMipmap(mfilter)) break;
          nvtt::Surface ls = t; if (gm) { ls.detach(); if (am == "Premultiply" && !X26) ls.premultiplyAlpha(); if (go == "sRGB") agamma::apply(ls, 3, 0.f); else if (go == "2.2") agamma::apply(ls, 1, 2.2f); }
          Level n{t.width(), t.height(), {}}; const float *q[4] = {ls.channel(0), ls.channel(1), ls.channel(2), ls.channel(3)}; put(n, q);
          levels.push_back(n);
        }
      }
    } else {
    if (o.count("normal_map")) nmEnc(s);
    vk = o.count("srgb_format") ? 43 : 37; Level l{W, H, {}}; l.data.resize(W * H * 4);
    const float *c[4] = {s.channel(0), s.channel(1), s.channel(2), s.channel(3)};
    for (int i = 0; i < W * H; i++) for (int k = 0; k < 4; k++) { float v = c[k][i]; v = v < 0 ? 0 : v > 1 ? 1 : v; if (guard && k < 3) { float t = v * 255.f - floorf(v * 255.f); if (fabsf(t - 0.5f) < 0.04f) return refuse("a pixel value lies within 0.04 of a rounding tie; Apple's gamma curve may round it the other way"); } l.data[i * 4 + k] = q8(v); }
    levels.push_back(l);
    int maxMips = o.count("max_mipmaps") ? atoi(o["max_mipmaps"].c_str()) : 64;
    if (maxMips > 1 && !isExr) {  // RGBA8 mip chain: each level is 8-bit of the float chain (continued from the unclamped level, like the compressed path)
      std::string mf = o.count("mipmap_filter") ? o["mipmap_filter"] : "Kaiser";
      if (mf != "Box" && mf != "Triangle" && mf != "Kaiser") return refuse("mipmap_filter " + mf);
      nvtt::MipmapFilter mfilter = mf == "Box" ? nvtt::MipmapFilter_Box : mf == "Triangle" ? nvtt::MipmapFilter_Triangle : nvtt::MipmapFilter_Kaiser;
      s.setWrapMode(X26 && o.count("wrap_mode") ? wrapOf(o["wrap_mode"]) : nvtt::WrapMode_Mirror);  // --wrap_mode is recorded in TC_Options but does not change the pixels in the oracle (lab-mip-swatch-wrap-*)
      int gmode = (!gi.empty() || !go.empty() || am == "Premultiply") ? 1 : 0;  // gamma chains: gamma_in, filter, then gamma_out per level
      if (gmode) floatSrc = linSrc;
      s = floatSrc; s.setWrapMode(X26 && o.count("wrap_mode") ? wrapOf(o["wrap_mode"]) : nvtt::WrapMode_Mirror); if (o.count("normal_map")) nmEnc(s);  // the normal-map chain continues from the encoded level 0
      while ((int)levels.size() < maxMips && !(s.width() == 1 && s.height() == 1)) {
        if (mf == "Box") halve(s, "Box"); else if (!s.buildNextMipmap(mfilter)) break;
        nvtt::Surface ls = s; if (am == "Premultiply" && !X26) { ls.detach(); ls.premultiplyAlpha(); }  /* Xcode 27: the chain filters straight colour; each level is premultiplied, then gamma_out. Xcode 26 premultiplies level 0 only */ if (gmode) { if (go == "sRGB") agamma::apply(ls, 3, 0.f); else if (go == "2.2") agamma::apply(ls, 1, 2.2f); }
        if (o.count("normal_map")) { nmEnc(ls); s = ls; }
        Level n{s.width(), s.height(), {}}; n.data.resize(n.w * n.h * 4); const float *q[4] = {ls.channel(0), ls.channel(1), ls.channel(2), ls.channel(3)};
        if (getenv("TC27_DUMP")) { FILE *df = fopen(getenv("TC27_DUMP"), "ab"); fwrite(&n.w, 4, 1, df); fwrite(&n.h, 4, 1, df); for (int i = 0; i < n.w * n.h; i++) for (int k = 0; k < 4; k++) fwrite(&q[k][i], 4, 1, df); fclose(df); }
        for (int i = 0; i < n.w * n.h; i++) for (int k = 0; k < 4; k++) { float v = q[k][i]; v = v < 0 ? 0 : v > 1 ? 1 : v; n.data[i * 4 + k] = q8(v); }
        levels.push_back(n);
      }
    }
    }
  } else {
    std::string mf = o.count("mipmap_filter") ? o["mipmap_filter"] : "Kaiser";
    nvtt::MipmapFilter mfilter = mf == "Box" ? nvtt::MipmapFilter_Box : mf == "Triangle" ? nvtt::MipmapFilter_Triangle : nvtt::MipmapFilter_Kaiser;
    if (mf != "Box" && mf != "Triangle" && mf != "Kaiser") return refuse("mipmap_filter " + mf);
    int maxMips = o.count("max_mipmaps") ? atoi(o["max_mipmaps"].c_str()) : 64;
    s.setWrapMode(X26 && o.count("wrap_mode") ? wrapOf(o["wrap_mode"]) : nvtt::WrapMode_Mirror);  // NVTT's default; --wrap_mode=Clamp gives the same bytes in the oracle (cmp-BC1-wrap-clamp), other modes are refused
    if (X26 && fmt == "BC1" && o.count("compression_quality") && o["compression_quality"] == "Highest") {  // STB (compressor=STB): equal for every level but a 1x1 one
      int ww = s.width(), hh = s.height(), nlev = 1; while (ww > 1 || hh > 1) { ww = ww > 1 ? ww / 2 : 1; hh = hh > 1 ? hh / 2 : 1; nlev++; }
      if (maxMips >= nlev && !getenv("TC27_X26EXP")) return refuse("Xcode 26: BC1 at Highest (compressor=STB) with a 1x1 mip level: Apple's STB build writes other endpoints for the single pixel than the pinned stb_dxt.h (lab-q-BC1-Highest level 6, 2 bytes)");
    }
    std::string quality = o.count("compression_quality") ? o["compression_quality"] : "Production";
    bool etc2 = fmt == "ETC2_RGB8" || fmt == "ETC2_RGB8A1" || fmt == "EAC_RGBA8" || fmt == "EAC_RG11" || (X26 && fmt == "EAC_R11");
    comp = o.count("compressor") ? o["compressor"] : o.count("normal_map") ? "NVTT" : etc2 ? "ETC2COMP" : (!X26 && (fmt == "BC4" || fmt == "BC5")) || (fmt == "BC7" && quality == "Fastest") ? "ISPC" : fmt.rfind("ASTC", 0) == 0 ? "ARM" : "NVTT";
    if (X26 && fmt == "BC1" && !o.count("compressor") && o.count("compression_quality") && o["compression_quality"] == "Highest") comp = "STB";
    static const std::map<std::string, unsigned> VK = {{"BC1", 133}, {"BC3", 137}, {"BC4", 139}, {"BC5", 141}, {"BC7", 145}, {"BC6U", 143}, {"BC6S", 144}, {"ETC2_RGB8", 147}, {"ETC2_RGB8A1", 149}, {"EAC_RGBA8", 151}, {"EAC_R11", 153}, {"EAC_RG11", 155}, {"ASTC4x4", 157}, {"ASTC5x4", 159}, {"ASTC5x5", 161}, {"ASTC6x5", 163}, {"ASTC6x6", 165}, {"ASTC8x5", 167}, {"ASTC8x6", 169}, {"ASTC8x8", 171}, {"ASTC10x5", 173}, {"ASTC10x6", 175}, {"ASTC10x8", 177}, {"ASTC10x10", 179}, {"ASTC12x10", 181}, {"ASTC12x12", 183}};
    const bool astcHdr = fmt.size() > 4 && fmt.compare(fmt.size() - 4, 4, "_HDR") == 0 && fmt.rfind("ASTC", 0) == 0;
    const std::string bfmt = astcHdr ? fmt.substr(0, fmt.size() - 4) : fmt;
    if (!VK.count(bfmt)) return refuse("compression_format " + fmt);
    if (astcHdr && (o.count("srgb_format") || !isExr)) return refuse("ASTC HDR needs float input and no srgb_format");
    if (isExr && !astcHdr && fmt != "BC6U" && fmt != "BC6S" && !(o.count("rgbm_encoding") && fmt == "BC7") && !(fmt == "RGBA32" || fmt == "RGBA16")) return refuse("float input with " + fmt);
    if (!isExr && astcHdr) return refuse("ASTC HDR needs float input");
    if (o.count("srgb_format") && (fmt.rfind("ETC2", 0) == 0 || fmt.rfind("EAC", 0) == 0) && fmt != "ETC2_RGB8") return refuse("srgb_format with ETC2/EAC other than ETC2_RGB8: only ETC2_RGB8 was measured (lab-srgb-ETC2)");
    vk = astcHdr ? 1000066000u + (VK.at(bfmt) - 157) / 2 : VK.at(fmt) + (o.count("srgb_format") && (fmt == "BC1" || fmt == "BC3" || fmt == "BC7" || fmt == "ETC2_RGB8" || fmt.rfind("ASTC", 0) == 0) ? 1 : 0);
    if (!getenv("TC27_EXPERIMENTAL")) {
      if (fmt.rfind("ASTC", 0) == 0 && go == "2.2") return refuse("ASTC with gamma_out=2.2: the profile rule was measured for sRGB only");
    }
    bool astc = fmt.rfind("ASTC", 0) == 0; if (astc) sscanf(fmt.c_str() + 4, "%dx%d", &abw, &abh);
    if (!o.count("compressor") && astc) comp = "ARM";
    if (comp != "NVTT" && !(X26 && comp == "STB") && !(comp == "ISPC" && (fmt == "BC4" || fmt == "BC5" || fmt == "BC7")) && comp != "ARM" && comp != "ETC2COMP" && !getenv("TC27_EXPERIMENTAL")) return refuse("compressor " + comp + " for " + fmt + ": built but not byte-equal to the oracle (one block of the first mip differs; set TC27_EXPERIMENTAL=1 to write it anyway)");
    nvtt::CompressionOptions co; if (X26 && fmt == "BC1" && quality == "Highest") co.setExternalCompressor("stb");  // Xcode 26: compressor=STB at Highest
    co.setFormat(fmt == "EAC_R11" ? nvtt::Format_ETC2_R : fmt == "BC1" ? ((am == "Preserve" || am == "Premultiply") ? nvtt::Format_BC1a : nvtt::Format_BC1) : fmt == "BC3" ? (o.count("normal_map") ? nvtt::Format_BC3n : nvtt::Format_BC3) : fmt == "BC4" ? nvtt::Format_BC4 : fmt == "BC5" ? nvtt::Format_BC5 : (fmt == "BC6U" || fmt == "BC6S") ? nvtt::Format_BC6 : nvtt::Format_BC7);
    { const char *qq = getenv("TC27_Q"); int qi = qq ? atoi(qq) : quality == "Fastest" ? 0 : quality == "Normal" ? 1 : quality == "Highest" ? 3 : 2; co.setQuality(qi == 0 ? nvtt::Quality_Fastest : qi == 1 ? nvtt::Quality_Normal : qi == 2 ? nvtt::Quality_Production : nvtt::Quality_Highest); }
    if (fmt == "BC6S") co.setPixelType(nvtt::PixelType_Float);  // NVTT picks ZOH's signed half format for every pixel type but the unsigned ones
    float wr = getenv("TC27_WR") ? atof(getenv("TC27_WR")) : 1, wg = getenv("TC27_WG") ? atof(getenv("TC27_WG")) : 1, wb = getenv("TC27_WB") ? atof(getenv("TC27_WB")) : 1;
    co.setColorWeights(wr, wg, wb);
    nvtt::Surface linChain = linSrc;  // gamma_in applied, straight alpha: with gamma_out or premultiply each level is filtered here and then converted (lab-gm-*, lab-srgb7-*)
    const bool gch = !go.empty() || am == "Premultiply";
    for (int lvl = 0;; lvl++) {
      if (fmt == "EAC_R11" && !X26) {  /* NVTT's ETC2 R encoder reads the green channel (compress_eac input_channel=1); the oracle encodes red */ nvtt::Surface t = s; s.copyChannel(t, 0, 1); }
      nvtt::Context ctx; ctx.enableCudaAcceleration(false);  // a fresh context per level: reusing one hangs NVTT's BC7 task dispatcher on the second call
      if (X26 && !isExr && lvl > 0 && getenv("TC27_Q26")) { s.detach(); int n = s.width() * s.height(); for (int ch = 0; ch < 4; ch++) { float *p = const_cast<float *>(s.channel(ch)); for (int i = 0; i < n; i++) { float v = p[i]; v = v < 0 ? 0 : v > 1 ? 1 : v; p[i] = q8(v) / 255.0f; } } }
      if (getenv("TC27_R8") && (lvl == 0 ? strchr(getenv("TC27_R8"), '0') : strchr(getenv("TC27_R8"), 'm'))) round8(s);

      if (o.count("normal_map")) nmEnc(s);
      if (x26a) { s.setAlphaMode(getenv("TC27_X26A")[0] == 50 ? nvtt::AlphaMode_Transparency : nvtt::AlphaMode_None); }
      nvtt::Surface chain = s;  // the mip chain continues from the unclamped level: clamping the chain changes later levels

      if ((!isExr || o.count("rgbm_encoding")) && !(X26 && (fmt == "BC1" || (fmt == "BC7" && comp == "NVTT")) && lvl > 0)) for (int ch = 0; ch < 4; ch++) s.clamp(ch, 0.0f, 1.0f);
      if (X26 && fmt == "BC7" && comp == "NVTT" && lvl > 0) {  // Xcode 26's NVTT BC7 aborts (assertion unq <= 255, exit 139, no file) on a level with a channel outside [0, 1]
        // 11.INIX-599: float noise of the resampler (odd.png level 1: alpha 1.00000024) does not abort; Apple wrote cmp-BC7-highest, -linear and -srgb and tc27 writes them byte-equal
        // unclamped. Proven: overshoot up to 2.4e-7 writes, swatch.png (-0.025 to 1.027, 8-bit -6 to 262) aborts; anything beyond 1e-6 stays refused as unmeasured.
        const float eps = 1e-6f; int n = s.width() * s.height(); for (int ch = 0; ch < 4; ch++) { const float *q = chain.channel(ch); for (int i = 0; i < n; i++) if (q[i] < -eps || q[i] > 1.f + eps) return refuse("Xcode 26 aborts (NVTT BC7 assertion, no file) on a mip level with a channel outside [0, 1]: cmp-BC7 on swatch.png; overshoot between 1e-6 and one 8-bit step is unmeasured"); } }
      if (x26a) s.scaleBias(3, 0.0f, 1.0f);
      if (X26 && getenv("TC27_CC")) chain = s;
      // Kaiser mips overshoot; unclamped input hangs NVTT BC7 (Apple 26 aborted on it)
      int lw = s.width(), lh = s.height(); std::vector<unsigned char> d;
      if (comp == "NVTT" || (X26 && comp == "STB")) {
        struct H : nvtt::OutputHandler { std::vector<unsigned char> d; void beginImage(int, int, int, int, int, int) {} bool writeData(const void *p, int n) { d.insert(d.end(), (const unsigned char *)p, (const unsigned char *)p + n); return true; } void endImage() {} } hd;
        nvtt::OutputOptions oo; oo.setOutputHandler(&hd); oo.setContainer(nvtt::Container_DDS); oo.setOutputHeader(false);
        if (!ctx.compress(s, 0, 0, co, oo)) return refuse("compression failed");
        d = hd.d;
        if (fmt == "BC1" && (am == "Preserve" || am == "Premultiply") && quality == "Fastest" && !getenv("TC27_NOMASK")) {
          // Apple's QuickCompress::compressDXT1a ORs index 3 into the pixels whose alpha is 0 (the colour indices come from the opaque pixels packed in order, so an opaque pixel
          // after the packed count reads another pixel's colour; the source of NVTT has no such mask). lab-a-BC1-Fastest.
          const float *al = s.channel(3); const int bw = (lw + 3) / 4;
          auto a8 = [&](int x, int y) { if (x >= lw) x = lw - 1; if (y >= lh) y = lh - 1; return (int)floorf(fminf(fmaxf(al[y * lw + x], 0.f), 1.f) * 255.f + 0.5f); };
          // The binary builds the colour indices for pixel i from the i-th packed opaque colour (alpha above 127); positions past the packed count read uninitialised stack. A block whose
          // pixel past the count is not fully transparent has indices that depend on that stack (5 blocks of lab-a-BC1-Fastest differ): refuse those inputs.
          for (int by = 0; by * 4 < lh; by++) for (int bx = 0; bx < bw; bx++) {
            int num = 0; for (int i = 0; i < 16; i++) if (a8(bx * 4 + (i & 3), by * 4 + (i >> 2)) > 127) num++;
            if (num > 0) for (int i = num; i < 16; i++) if (a8(bx * 4 + (i & 3), by * 4 + (i >> 2)) != 0) return refuse("BC1 with alpha at Fastest quality: the binary reads uninitialised stack for the colour indices of this block (lab-a-BC1-Fastest)");
          }
          for (int by = 0; by * 4 < lh; by++) for (int bx = 0; bx < bw; bx++) {
            unsigned msk = 0; for (int i = 0; i < 16; i++) { int x = bx * 4 + (i & 3), y = by * 4 + (i >> 2); if (x >= lw) x = lw - 1; if (y >= lh) y = lh - 1; if (floorf(fminf(fmaxf(al[y * lw + x], 0.f), 1.f) * 255.f + 0.5f) == 0.f) msk |= 3u << (2 * i); }
            unsigned char *b = &d[(by * bw + bx) * 8 + 4]; unsigned v; memcpy(&v, b, 4); v |= msk; memcpy(b, &v, 4);
          }
        }
      } else if (comp == "ISPC") {
        int bpp = fmt == "BC4" ? 1 : fmt == "BC5" ? 2 : 4; int pw = (lw + 3) / 4 * 4, ph = (lh + 3) / 4 * 4; std::vector<unsigned char> px(pw * ph * bpp);
        const float *c[4] = {s.channel(0), s.channel(1), s.channel(2), s.channel(3)};
        for (int y = 0; y < ph; y++) for (int x = 0; x < pw; x++) { int sx = std::min(x, lw - 1), sy = std::min(y, lh - 1); for (int k = 0; k < bpp; k++) { float v = c[k][sy * lw + sx]; v = v < 0 ? 0 : v > 1 ? 1 : v; px[(y * pw + x) * bpp + k] = to8(v); } }
        rgba_surface sf{px.data(), pw, ph, pw * bpp}; d.resize((pw / 4) * (ph / 4) * (fmt == "BC4" ? 8 : 16));
        if (fmt == "BC4" || fmt == "BC5") {
          int nch = fmt == "BC4" ? 1 : 2, bs = fmt == "BC4" ? 8 : 16;
          for (int by = 0; by < ph / 4; by++) for (int bx = 0; bx < pw / 4; bx++) for (int ch = 0; ch < nch; ch++) { float blk[16];
            for (int i = 0; i < 16; i++) blk[i] = px[((by * 4 + i / 4) * pw + bx * 4 + i % 4) * bpp + ch]; bc4_block(blk, &d[(by * (pw / 4) + bx) * bs + ch * 8]); }
        }
        else { bc7_enc_settings st; const char *pr = getenv("TC27_PROFILE"); std::string p = pr ? pr : quality == "Fastest" ? "ultrafast" : quality == "Normal" ? "basic" : quality == "Highest" ? "slow" : "fast";  // measured on smooth64 (lab-q-BC7-ISPC-*)
           if (keepAlpha && !pr) p = "alpha_" + p;  /* with an alpha channel the alpha_* profiles of the same name (lab-a-BC7ISPC-*) */ bool al = p.rfind("alpha_", 0) == 0; if (al) p = p.substr(6);
          if (!al) { if (p == "ultrafast") GetProfile_ultrafast(&st); else if (p == "veryfast") GetProfile_veryfast(&st); else if (p == "fast") GetProfile_fast(&st); else if (p == "basic") GetProfile_basic(&st); else GetProfile_slow(&st); }
          else { if (p == "ultrafast") GetProfile_alpha_ultrafast(&st); else if (p == "veryfast") GetProfile_alpha_veryfast(&st); else if (p == "fast") GetProfile_alpha_fast(&st); else if (p == "basic") GetProfile_alpha_basic(&st); else GetProfile_alpha_slow(&st); }
          CompressBlocksBC7(&sf, d.data(), &st); }
      } else if (comp == "ARM") {
        astcenc_config cfg; float qlv = quality == "Fastest" ? ASTCENC_PRE_FASTEST : quality == "Normal" ? ASTCENC_PRE_FAST : quality == "Highest" ? ASTCENC_PRE_EXHAUSTIVE : ASTCENC_PRE_MEDIUM;  // measured: Fastest 0, Normal 10, Production 60 (default), Highest 100 (lab-q-ASTC4x4-*)
        if (astcenc_config_init(astcHdr ? ASTCENC_PRF_HDR : (go == "sRGB" ? ASTCENC_PRF_LDR_SRGB : ASTCENC_PRF_LDR)  /* measured (lab-srgb7-ASTC*): the sRGB profile follows gamma_out=sRGB, not srgb_format */, abw, abh, 1, qlv, ASTCENC_FLG_USE_PERCEPTUAL, &cfg) != ASTCENC_SUCCESS) return refuse("astcenc config");
        astcenc_context *ac; if (astcenc_context_alloc(&cfg, 1, &ac) != ASTCENC_SUCCESS) return refuse("astcenc context");
        const nvtt::Surface &src = chain;  /* astcenc takes the unclamped float level (Kaiser overshoot kept): swatch levels 1 and 2 differ otherwise */ const float *c[4] = {src.channel(0), src.channel(1), src.channel(2), src.channel(3)};
        std::vector<unsigned char> px(lw * lh * 4); std::vector<float> pf(lw * lh * 4); bool f32 = true;  // float input: the 8-bit input path differs by up to 190 bytes
        for (int i = 0; i < lw * lh; i++) for (int k = 0; k < 4; k++) { float v = c[k][i];  px[i * 4 + k] = to8(v); if (k == 3 && !keepAlpha) v = 1.f; /* alpha dropped: exactly 1 (the filtered constant 1 carries rounding noise that moves astcenc choices on non-pot sizes) */ pf[i * 4 + k] = v; }
        void *slice = f32 ? (void *)pf.data() : (void *)px.data(); astcenc_image im{(unsigned)lw, (unsigned)lh, 1, f32 ? ASTCENC_TYPE_F32 : ASTCENC_TYPE_U8, &slice};
        astcenc_swizzle sw{ASTCENC_SWZ_R, ASTCENC_SWZ_G, ASTCENC_SWZ_B, ASTCENC_SWZ_A};
        d.resize(((lw + abw - 1) / abw) * ((lh + abh - 1) / abh) * 16);
        if (astcenc_compress_image(ac, &im, &sw, d.data(), d.size(), 0) != ASTCENC_SUCCESS) return refuse("astcenc compress");
        astcenc_context_free(ac);
      } else if (comp == "ETC2COMP") {
        std::vector<float> fl(lw * lh * 4); const float *c[4] = {s.channel(0), s.channel(1), s.channel(2), s.channel(3)};
        for (int i = 0; i < lw * lh; i++) for (int k = 0; k < 4; k++) { float v = c[k][i]; v = v < 0 ? 0 : v > 1 ? 1 : v; fl[i * 4 + k] = v; /* unquantised float levels (measured) */ }
        float effort = quality == "Fastest" ? 0.f : quality == "Normal" ? 40.f : quality == "Highest" ? 100.f : 80.f;  // measured: lab-q-ETC2_RGB8-* (Production matches 75 to 90)
        Etc::Image::Format ef = fmt == "EAC_R11" ? Etc::Image::Format::R11 : fmt == "ETC2_RGB8" ? Etc::Image::Format::RGB8 : fmt == "ETC2_RGB8A1" ? Etc::Image::Format::RGB8A1 : fmt == "EAC_RGBA8" ? Etc::Image::Format::RGBA8 : Etc::Image::Format::RG11;
        unsigned char *bits; unsigned nb, ew, eh; int ms;
        Etc::Encode(fl.data(), lw, lh, ef, Etc::REC709, effort, 1, 1, &bits, &nb, &ew, &eh, &ms, false);
        d.assign(bits, bits + nb);
      } else return refuse("compressor " + comp);
      levels.push_back(Level{lw, lh, d});
      if ((int)levels.size() >= maxMips) break;
      if (lw == 1 && lh == 1) break;
      if (gch) {
        linChain.setWrapMode(X26 && o.count("wrap_mode") ? wrapOf(o["wrap_mode"]) : nvtt::WrapMode_Mirror);
        if (mf == "Box") halve(linChain, "Box"); else if (!linChain.buildNextMipmap(mfilter)) break;
        s = linChain; s.detach();
        if (am == "Premultiply" && !X26) s.premultiplyAlpha();  // Xcode 26 premultiplies level 0 only; the chain filters the straight image
        if (go == "sRGB") agamma::apply(s, 3, 0.f); else if (go == "2.2") agamma::apply(s, 1, 2.2f);
      } else {
        if (rgbmOn) {
          rgbmRaw.setWrapMode(X26 && o.count("wrap_mode") ? wrapOf(o["wrap_mode"]) : nvtt::WrapMode_Mirror);
          if (mf == "Box") halve(rgbmRaw, "Box"); else if (!rgbmRaw.buildNextMipmap(mfilter)) break;
          s = rgbmRaw; rgbmEnc(s);
        } else {
          s = chain;
          if (mf == "Box") halve(s, "Box"); else if (!s.buildNextMipmap(mfilter)) break;
        }
      }
    }
  }
  // KTX2 container
  std::vector<unsigned char> dfd; for (auto &e : DFD_TABLE) if (e.vk == vk) dfd = unhex(e.hex);
  if (dfd.empty() && (vk == 134 || vk == 138 || vk == 148)) { for (auto &e : DFD_TABLE) if (e.vk == vk - 1) dfd = unhex(e.hex); if (!dfd.empty()) { dfd[14] = 2; if (vk == 138) dfd[31] |= 0x10; } }  // sRGB BC1/BC3: transfer byte, alpha stays linear
  if (dfd.empty() && vk >= 1000066000u) { for (auto &e : DFD_TABLE) if (e.vk == 1000066000u) dfd = unhex(e.hex); dfd[16] = abw - 1; dfd[17] = abh - 1; }
  if (dfd.empty() && vk >= 157 && vk <= 184) {  // ASTC LDR: the 4x4 descriptor with the block size (bytes 16, 17) and the transfer function (byte 14) patched
    for (auto &e : DFD_TABLE) if (e.vk == 157) dfd = unhex(e.hex);
    dfd[16] = abw - 1; dfd[17] = abh - 1; if (vk % 2 == 0) dfd[14] = 2;
  }
  if (o.count("gamut_in") && o["gamut_in"] == "DisplayP3" && dfd.size() > 13) dfd[13] = 0x0a;  // colour primaries: Display P3 (the pixels are not converted)
  if (am == "Premultiply" && dfd.size() > 15) dfd[15] |= 1;  // the alpha-premultiplied bit of the data format descriptor
  if (dfd.empty()) return refuse("no data format descriptor for vkFormat " + std::to_string(vk));
  std::vector<unsigned char> kvd;
  { auto e = kv_entry("KTXwriter", o.count("disable_annotation") ? "Unidentified app / libktx v4.0" : (X26 ? "Apple TextureConverter 4.0.200200 / libktx v4.0" : "Apple TextureConverter 5.0.220200 / libktx v4.0")); kvd.insert(kvd.end(), e.begin(), e.end()); }
  if (!o.count("disable_annotation")) {
    // TC_Options: the options in the tool's own order
    std::vector<std::pair<std::string, std::string>> ord; auto add = [&](const char *k, const std::string &v) { ord.push_back({k, v}); };
    if (!convert) add("compressor", comp);
    add("compression_format", fmt);
    if (o.count("compression_quality") && o["compression_quality"] != "Production") add("compression_quality", o["compression_quality"]);  // Production is the default
    if (o.count("channel_weighting") && o["channel_weighting"] != "Perceptual") add("channel_weighting", o["channel_weighting"]);
    if (o.count("gamma_in")) add("gamma_in", gi); if (o.count("gamma_out")) add("gamma_out", go);
    if (o.count("srgb_format")) add("srgb_format", "true");
    add("max_mipmaps", o.count("max_mipmaps") ? o["max_mipmaps"] : "");
    if (o.count("normal_map")) add("normal_map", "true");
    if (o.count("rgbm_encoding")) add("rgbm_encoding", "true");
    if (!convert && o.count("max_mipmaps")) {}  // printed after the format options like the oracle (see add of max_mipmaps below)
    if (o.count("mipmap_filter") && o["mipmap_filter"] != "Kaiser") add("mipmap_filter", o["mipmap_filter"]);  // Kaiser is the default and not printed
    if (o.count("alpha_mode") && am != "Ignore") add("alpha_mode", am);
    if (o.count("alpha_reference")) add("alpha_reference", o["alpha_reference"]);
    if (o.count("alpha_to_coverage")) add("alpha_to_coverage", "true");
    if (o.count("scale_range")) add("scale_range", "true");
    if (o.count("crop_uniform_content")) add("crop_uniform_content", "true");
    if (o.count("max_extent")) add("max_extent", o["max_extent"]);
    if (o.count("resize_filter") && rf != "Mitchell") add("resize_filter", rf);
    if (o.count("wrap_mode") && o["wrap_mode"] != "Mirror") add("wrap_mode", o["wrap_mode"]);  // Mirror is the default and not printed
    if (o.count("resize_round_mode") && o["resize_round_mode"] != "None") add("resize_round_mode", o["resize_round_mode"]);  // observed to change nothing in the oracle (sizes stay as the halving gives them)
    std::string s2; for (auto &p : ord) { if (p.second.empty() && p.first == "max_mipmaps") continue; if (!s2.empty()) s2 += " "; s2 += p.first + "=" + p.second; }
    auto e = kv_entry("TC_Options", s2); kvd.insert(kvd.end(), e.begin(), e.end());
    auto v = kv_entry("TC_Version", X26 ? "4.0.200200" : "5.0.220200"); kvd.insert(kvd.end(), v.begin(), v.end());
    if (o.count("normal_map") && !X26) {  // Xcode 27 only: com.apple.image.normalMap = int32 1 (no trailing NUL in the length)
      std::string k = "com.apple.image.normalMap"; std::vector<unsigned char> e; put32(e, (unsigned)(k.size() + 1 + 4)); e.insert(e.end(), k.begin(), k.end()); e.push_back(0); put32(e, 1); while (e.size() % 4) e.push_back(0); kvd.insert(kvd.end(), e.begin(), e.end());
    }
  }
  unsigned nl = (unsigned)levels.size(); unsigned dfdo = 80 + 24 * nl, kvo = dfdo + (unsigned)dfd.size();
  unsigned long long pos = kvo + kvd.size(); unsigned align = convert ? (fmt == "RGBA32" ? 16 : fmt == "RGBA16" ? 8 : 4) : (fmt == "BC1" || fmt == "BC4" || fmt == "ETC2_RGB8" || fmt == "ETC2_RGB8A1" || fmt == "EAC_R11" ? 8 : 16); pos = (pos + align - 1) / align * align;
  std::vector<unsigned long long> offs(nl);
  for (int i = nl - 1; i >= 0; i--) { offs[i] = pos; pos += levels[i].data.size(); pos = (pos + align - 1) / align * align; }
  std::vector<unsigned char> f = {0xab, 'K', 'T', 'X', ' ', '2', '0', 0xbb, '\r', '\n', 0x1a, '\n'};
  put32(f, vk); put32(f, typeSize); put32(f, W); put32(f, H); put32(f, 0); put32(f, 0); put32(f, 1); put32(f, nl); put32(f, 0);
  put32(f, dfdo); put32(f, (unsigned)dfd.size()); put32(f, kvo); put32(f, (unsigned)kvd.size()); put64(f, 0); put64(f, 0);
  for (unsigned i = 0; i < nl; i++) { put64(f, offs[i]); put64(f, levels[i].data.size()); put64(f, levels[i].data.size()); }
  f.insert(f.end(), dfd.begin(), dfd.end()); f.insert(f.end(), kvd.begin(), kvd.end());
  for (int i = nl - 1; i >= 0; i--) { while (f.size() < offs[i]) f.push_back(0); f.insert(f.end(), levels[i].data.begin(), levels[i].data.end()); }
  FILE *fp = fopen(out.c_str(), "wb"); if (!fp) return refuse("cannot write " + out); fwrite(f.data(), 1, f.size(), fp); fclose(fp);
  return 0;
}
