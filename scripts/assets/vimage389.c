// 4.INIX-389: vImageConvolve_PlanarF as CoreUI calls it for the visionOS icon normal field (13 x 13 Gaussian taps, background 0, flags kvImageBackgroundColorFill).
//   vimage389 taps                         the 169 taps as float bits (expf and the double product, as CoreUI builds them)
//   vimage389 layer UX.bin UY.bin OUT.bin  both unit-gradient planes (1024 x 1024 float32) convolved; OUT = int8 (x, y) interleaved, trunc(128 v) as CoreUI stores it;
//                                          prints the pixels where the float result differs from the exact double sum, with the float bits
//   vimage389 probe OX                     summation order of one output pixel (column OX + 6 modulo 16 fixed): for every pair of taps (A, C) the number of taps B that survive when A = +2^25, C = -2^25, B = 1
//                                          (taps carry powers of two so that products are exact); the cells start at column OX
#include <Accelerate/Accelerate.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#define N 1024
static float K[169];
static void taps(void) {
  for (int i = 0; i < 13; i++) for (int j = 0; j < 13; j++) {
    float d2 = (float)((6 - i) * (6 - i) + (6 - j) * (6 - j));
    float e = expf(d2 * -0.125f);
    K[i * 13 + j] = (float)((double)e * 0.039788735772973836);
  }
}
static float *load(const char *p) {
  float *a = malloc(N * N * 4); FILE *f = fopen(p, "rb"); if (!f || fread(a, 4, N * N, f) != N * N) { fprintf(stderr, "read %s\n", p); exit(1); } fclose(f); return a;
}
static void conv(float *src, float *dst, int w, int h, const float *k) {
  vImage_Buffer s = {src, h, w, w * 4}, d = {dst, h, w, w * 4};
  vImage_Error e = vImageConvolve_PlanarF(&s, &d, NULL, 0, 0, k, 13, 13, 0.0f, kvImageBackgroundColorFill);
  if (e) { fprintf(stderr, "vImage error %ld\n", (long)e); exit(1); }
}
static int taps_main(void) { for (int i = 0; i < 169; i++) printf("%08x%c", *(uint32_t *)&K[i], i % 13 == 12 ? '\n' : ' '); return 0; }
static int layer_main(char **a) {
  float *u[2] = {load(a[0]), load(a[1])}; float *o = malloc(N * N * 4); int8_t *out = malloc(N * N * 2); long diff = 0;
  for (int c = 0; c < 2; c++) {
    conv(u[c], o, N, N, K);
    for (int y = 0; y < N; y++) for (int x = 0; x < N; x++) {
      float v = o[y * N + x]; out[(y * N + x) * 2 + c] = (int8_t)(int32_t)(v * 128.0f);
      double s = 0; int near = fabsf(v * 128.0f - roundf(v * 128.0f)) < 1e-3f;
      if (near) {
        for (int i = 0; i < 13; i++) for (int j = 0; j < 13; j++) { int yy = y + i - 6, xx = x + j - 6; if (yy >= 0 && yy < N && xx >= 0 && xx < N) s += (double)K[i * 13 + j] * (double)u[c][yy * N + xx]; }
        float f = (float)s; if ((int8_t)(int32_t)(f * 128.0f) != (int8_t)(int32_t)(v * 128.0f)) { diff++; printf("D %d %d %d %08x %.17g\n", c, y, x, *(uint32_t *)&v, s); }
      }
    }
  }
  FILE *f = fopen(a[2], "wb"); fwrite(out, 1, N * N * 2, f); fclose(f); printf("differs from the exact sum: %ld\n", diff); return 0;
}
static int probe_main(int ox) {
  int nx = 256, ny = 256, W = ox + 16 * nx, H = 16 * ny;  // cells on a pitch of 16 (13 x 13 used), so that every output pixel has the same column modulo 16 (vector lane); the output pixel is the cell centre
  float *src = calloc((size_t)W * H, 4), *dst = calloc((size_t)W * H, 4); float P[169]; int cells = nx * ny;
  for (int t = 0; t < 169; t++) P[t] = (t % 3 == 0) ? 0.5f : (t % 3 == 1) ? 1.0f : 2.0f;  // power of two taps: every product is exact
  static int surv[169][169];
  int pairs[14196][2], np = 0; for (int a = 0; a < 169; a++) for (int c = a + 1; c < 169; c++) { pairs[np][0] = a; pairs[np][1] = c; np++; }
  int per = 167; int done = 0;
  while (done < np) {
    memset(src, 0, (size_t)W * H * 4); int used = 0; int first = done;
    while (done < np && used + per <= cells) {
      int a = pairs[done][0], c = pairs[done][1];
      for (int b = 0, e = 0; b < 169; b++) { if (b == a || b == c) continue;
        int cell = used + e; int cy = (cell / nx) * 16, cx = ox + (cell % nx) * 16;
        src[(cy + a / 13) * W + cx + a % 13] = 33554432.0f / P[a]; src[(cy + c / 13) * W + cx + c % 13] = -33554432.0f / P[c]; src[(cy + b / 13) * W + cx + b % 13] = 1.0f / P[b]; e++; }
      used += per; done++;
    }
    conv(src, dst, W, H, P);
    int u2 = 0;
    for (int p = first; p < done; p++) { int cnt = 0;
      for (int e = 0; e < per; e++, u2++) { int cy = (u2 / nx) * 16 + 6, cx = ox + (u2 % nx) * 16 + 6; float r = dst[cy * W + cx]; if (r == 1.0f) cnt++; else if (r != 0.0f) cnt += 1000; }
      surv[pairs[p][0]][pairs[p][1]] = cnt; }
  }
  for (int a = 0; a < 169; a++) { for (int c = 0; c < 169; c++) printf("%d ", c > a ? surv[a][c] : c < a ? surv[c][a] : -1); printf("\n"); }
  return 0;
}
int main(int argc, char **argv) {
  taps();
  if (argc == 2 && !strcmp(argv[1], "taps")) return taps_main();
  if (argc == 5 && !strcmp(argv[1], "layer")) return layer_main(argv + 2);
  if (argc == 3 && !strcmp(argv[1], "probe")) return probe_main(atoi(argv[2]));
  fprintf(stderr, "usage: see the header\n"); return 2;
}
