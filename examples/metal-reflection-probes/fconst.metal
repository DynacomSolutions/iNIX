#include <metal_stdlib>
using namespace metal;
constant int ci [[function_constant(0)]];
constant uint cu [[function_constant(1)]];
constant half ch [[function_constant(2)]];
constant bool cb [[function_constant(3)]];
constant float cf [[function_constant(4)]];
constant short cs [[function_constant(5)]];
constant float4 c4 [[function_constant(6)]];
constant bool has_ci = is_function_constant_defined(ci);
kernel void k_fc(device float *o [[buffer(0)]], uint i [[thread_position_in_grid]]) { float v = 0; if (has_ci) v += ci; v += cu + float(ch) + cb + cf + cs + c4.x; o[i] = v; }
