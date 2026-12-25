// Apple's PixelBuffer::ToLinear / ToGamma / ToLinearFromSrgb / ToSrgb of TextureConverter 5.0.220200 (Xcode 27, arm64), read from the binary's disassembly (4.INIX-580).
// Each works on one plane of floats in groups of four: a group runs a vector log2/exp2 polynomial pair (degree 4 and 5, all multiply-adds fused), the tail (n mod 4) and any group
// that leaves the vector domain call libm powf. Constants and evaluation order are the binary's. (powf here is glibc's; Apple's libm may differ in the last bit.)
#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
#pragma clang fp contract(off)
#include "powf_tab.h"
namespace agamma {
// libsystem_m powf of macOS 26 (dyld shared cache of the same Cirrus image, arm64e): a log2 table (128 entries, double), a degree-4 polynomial, a 128-entry exp2 table and a two-term
// polynomial, all in double with fused multiply-adds; read from the disassembly (4.INIX-580). Normal positive x only; zero, denormals, inf and nan go to glibc.
static inline float apple_powf_core(float x, float y) {
  uint32_t ix; memcpy(&ix, &x, 4);
  uint32_t tmp = ix - 0x3f338000u;
  uint32_t i = (tmp >> 16) & 0x7f;
  uint32_t top = tmp & 0xff800000u;
  uint32_t iz = ix - top;
  int32_t k128 = (int32_t)top >> 16;
  double invc, logc; memcpy(&invc, &POWF_LOG[2 * i], 8); memcpy(&logc, &POWF_LOG[2 * i + 1], 8);
  float zf; memcpy(&zf, &iz, 4); double z = zf;
  double r = fma(z, invc, -1.0);
  double y0 = logc + (double)k128;
  double r2 = r * r;
  double A[4]; for (int j = 0; j < 4; j++) memcpy(&A[j], &POWF_A[j], 8);
  double p = fma(r, A[0], A[1]), q = fma(r, A[2], A[3]);
  p = fma(p, r2, q);
  double logx = fma(p, r, y0);
  double ylogx = (double)y * logx;
  ylogx = fmin(ylogx, 32768.0); ylogx = fmax(ylogx, -32768.0);
  double kd = round(ylogx);
  int64_t ki = (int64_t)kd;
  double rr = ylogx - kd;
  uint64_t t = POWF_EXP[ki & 0x7f] + ((uint64_t)ki << 45);
  double C0, C1; memcpy(&C0, &POWF_C[0], 8); memcpy(&C1, &POWF_C[1], 8);
  double d1 = fma(C0, rr, C1);
  double s; memcpy(&s, &t, 8);
  double d0 = d1 * rr;
  d0 = fma(d0, s, s);
  return (float)d0;
}
static inline float apple_powf(float x, float y) {
  uint32_t ix; memcpy(&ix, &x, 4);
  if (ix < 0x00800000u || ix >= 0x7f800000u) return powf(x, y);
  return apple_powf_core(x, y);
}
static inline float F(uint32_t u) { float f; memcpy(&f, &u, 4); return f; }
static inline uint32_t U(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
// y = x ^ k for 0 <= x <= 1 (the vector body). Returns the lane value.
static inline float vpow(float x, float k) {
  uint32_t u = U(x);
  int e = (int)((u >> 23) & 0xff) - 127; float ef = (float)e;
  float m = F((u & 0x7fffffu) | 0x3f800000u);
  float a = fmaf(F(0x3d74552fu), m, F(0xbeee7397u));
  float b = fmaf(m, a, F(0x3fbd96ddu));
  float c = fmaf(m, b, F(0xc02153f6u));
  float d = fmaf(m, c, F(0x4038d96cu));
  float L = (m + -1.0f) * d; L = L + ef;
  float t = L * k;
  t = fmaxf(t, F(0xc2fdffffu)); t = fminf(t, F(0x43010000u));
  int i = (int)(t + -0.5f); float f = t - (float)i;
  float q = fmaf(F(0x3af61905u), f, F(0x3c134806u));
  q = fmaf(f, q, F(0x3d64aa23u)); q = fmaf(f, q, F(0x3e75ead4u)); q = fmaf(f, q, F(0x3f31727bu)); q = fmaf(f, q, F(0x3f7fffffu));
  return q * F((uint32_t)((i << 23) + 0x3f800000));
}
// ToLinear(g) with k = g, ToGamma(g) with k = 1/g
static inline void pow_plane(float *p, int n, float k) {
  if (k == 1.0f) return;  // both entry points return at gamma 1
  int i = 0;
  if (n >= 4) {
    for (;;) {
      float v[4], mx = 0.f; for (int j = 0; j < 4; j++) { v[j] = fmaxf(p[i + j], 0.f); mx = fmaxf(mx, v[j]); }
      if (mx <= 1.0f) { for (int j = 0; j < 4; j++) p[i + j] = k == 0.f ? 1.0f : vpow(v[j], k); }
      else for (int j = 0; j < 4; j++) p[i + j] = apple_powf(p[i + j] < 0 ? 0.f : p[i + j], k);
      int w9 = i; i += 4; if (!(w9 + 8 <= n)) break;
    }
  }
  for (; i < n; i++) p[i] = apple_powf(p[i] < 0 ? 0.f : p[i], k);
}
static inline void to_linear_from_srgb_plane(float *p, int n) {
  const float T = F(0x3d25aee6u), K = F(0x3d9e8391u), OFF = F(0x3d6147aeu), INV = F(0x3f72a76fu), G = F(0x4019999au);
  int i = 0;
  if (n >= 4) {
    for (;;) {
      for (int j = 0; j < 4; j++) { float x = p[i + j]; float r = vpow((x + OFF) * INV, G); p[i + j] = T >= x ? x * K : r; }
      int w9 = i; i += 4; if (!(w9 + 8 <= n)) break;
    }
  }
  for (; i < n; i++) { float x = p[i]; p[i] = x <= T ? x / F(0x414eb852u) : apple_powf((x + OFF) / F(0x3f870a3du), G); }
}
static inline void to_srgb_plane(float *p, int n) {
  const float T = F(0x3b4d2e1cu), M = F(0x414eb852u), K = F(0x3ed55555u), A = F(0x3f870a3du), B = F(0xbd6147aeu);
  int i = 0;
  if (n >= 4) {
    for (;;) {
      for (int j = 0; j < 4; j++) { float x = fminf(fmaxf(p[i + j], 0.f), 1.f); float r = vpow(x, K); r = r * A; r = r + B; p[i + j] = T >= x ? x * M : r; }
      int w9 = i; i += 4; if (!(w9 + 8 <= n)) break;
    }
  }
  for (; i < n; i++) { float x = p[i]; if (x <= 0.f) p[i] = 0.f; else if (x < T) p[i] = x * M; else if (x >= 1.f) p[i] = 1.f; else p[i] = fmaf(apple_powf(x, K), A, B); }
}
// apply to the colour planes of a surface
inline bool g_nvtt_curves = false;  // Xcode 26 mode (tc27 --xcode=26): NVTT's own Surface::toLinear/toGamma/toSrgb/toLinearFromSrgb, as the 26 binary has no PixelBuffer
template <class S> static inline void apply(S &s, int kind, float g) {
  if (g_nvtt_curves) {  // Xcode 26: NVTT's Surface::toLinear/toGamma (powf_11_5, powf_5_11: needs NV_USE_SSE=0 for the fused scalar code) and its sRGB functions with macOS libm's powf
    if (kind == 0) { s.toLinear(g); return; } if (kind == 1) { s.toGamma(g); return; }
    s.detach(); int n = s.width() * s.height();
    for (int ch = 0; ch < 3; ch++) { float *p = const_cast<float *>(s.channel(ch));
      for (int i = 0; i < n; i++) { float f = p[i];
        if (kind == 2) f = f < 0.0f ? 0.0f : f < 0.04045f ? f / 12.92f : f <= 1.0f ? apple_powf((f + 0.055f) / 1.055f, 2.4f) : 1.0f;
        else f = (f != f || f <= 0.0f) ? 0.0f : f <= 0.0031308f ? 12.92f * f : f <= 1.0f ? fmaf(apple_powf(f, 0.41666f), 1.055f, -0.055f) : 1.0f;
        p[i] = f; } }
    return; }  // kind 0 ToLinear(g), 1 ToGamma(g), 2 ToLinearFromSrgb, 3 ToSrgb
  s.detach();  // surfaces share their pixels copy-on-write; write into our own copy
  int n = s.width() * s.height();
  for (int ch = 0; ch < 3; ch++) {
    float *p = const_cast<float *>(s.channel(ch));
    if (kind == 0) pow_plane(p, n, g); else if (kind == 1) pow_plane(p, n, 1.0f / g); else if (kind == 2) to_linear_from_srgb_plane(p, n); else to_srgb_plane(p, n);
  }
}
}
#pragma clang fp contract(on)  // restore the translation unit's setting (contraction on, like Apple's arm64 build)
