// 4.INIX-646: Apple's float reciprocal, divide and transcendental functions over the whole float input range. Compiled on the Mac (fast math, as the corpus is) by
// scripts/metal-linux/capture646.sh; examples/vm-runtime-fixtures/src/fx646.swift drives it on the Mac and, through the Linux shim, on Vulkan.
// Unary kernels: input i of a dispatch is the float with bits base + i; the output is the result's bits, so no store can change a NaN.
// k holds constants the compiler must not see (so it cannot fold a candidate back into the function it imitates).
#include <metal_stdlib>
using namespace metal;

#define U(name, expr) \
kernel void name(device uint *o [[buffer(0)]], constant uint &base [[buffer(1)]], constant float4 &k [[buffer(2)]], uint i [[thread_position_in_grid]]) { \
    float x = as_type<float>(base + i); o[i] = as_type<uint>(float(expr)); }

U(u_rcp, 1.0f / x)
U(u_exp, exp(x))
U(u_exp2, exp2(x))
U(u_log, log(x))
U(u_log2, log2(x))
U(u_sqrt, sqrt(x))
U(u_rsqrt, rsqrt(x))
U(u_sin, sin(x))
U(u_cos, cos(x))
U(u_tan, tan(x))
U(u_sinpi, sinpi(x))
U(u_cospi, cospi(x))
U(u_divk, k.x / x)                              // a divide whose numerator the compiler does not know (k.x = 1)
// Candidate lowerings, compared bit for bit with the function they imitate.
U(c_exp_a, exp2(x * k.x))                       // exp: k.x = log2(e)
U(c_exp_b, exp2(fma(x, k.x, x * k.y)))          // exp: log2(e) in two parts
U(c_log_a, log2(x) * k.x)                       // log: k.x = ln 2
U(c_sqrt_a, x * rsqrt(x))
U(c_sin_a, sinpi(x * k.x))                      // sin and cos: k.x = 1 / pi
U(c_cos_a, cospi(x * k.x))
U(c_tan_a, sin(x * k.y) / cos(x * k.y))         // k.y = 1

// Binary kernels over pairs from buffers a and b.
#define B(name, expr) \
kernel void name(device uint *o [[buffer(0)]], const device float *a [[buffer(1)]], const device float *b [[buffer(2)]], constant float4 &k [[buffer(3)]], uint i [[thread_position_in_grid]]) { \
    float x = a[i], y = b[i]; o[i] = as_type<uint>(float(expr)); }

B(b_div, x / y)
B(b_mul, x * y)                                 // y = Apple's reciprocal of the divisor, from b_rcp
B(b_rcp, 1.0f / y)
B(b_pow, pow(x, y))
B(b_powr, powr(x, y))
B(b_fmod, fmod(x, y))
B(c_pow_a, exp2(y * log2(x)))
B(c_fmod_a, x - y * trunc(x / y))
B(c_fmod_b, fma(-y, trunc(x / y), x))
