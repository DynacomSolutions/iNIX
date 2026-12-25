#include <metal_stdlib>
using namespace metal;
kernel void broken(device float *o [[buffer(0)]]) { o[0] = ; }
