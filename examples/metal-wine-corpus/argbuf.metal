#include <metal_stdlib>
using namespace metal;

struct Args {
    device float *data [[id(0)]];
    constant float &scale [[id(1)]];
    texture2d<float, access::read> tex [[id(2)]];
};

kernel void use_args(device Args &args [[buffer(0)]], uint2 gid [[thread_position_in_grid]], uint i [[thread_index_in_threadgroup]]) {
    args.data[i] = args.tex.read(gid).x * args.scale;
}
