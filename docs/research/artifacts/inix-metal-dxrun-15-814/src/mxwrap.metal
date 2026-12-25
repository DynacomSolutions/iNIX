// 15.814: wrapper that gives the real engine MaterialX MSL fragments the prelude they expect.
#include <metal_stdlib>
using namespace metal;
struct lightshader { float3 intensity; float3 direction; };
struct LightData { float3 direction; float3 color; float3 position; float intensity; float decay_rate; float inner_angle; float outer_angle; };
#define vec2 float2
#define vec3 float3
#define vec4 float4
#include "mx_math.metal"
#include "mx_point_light.metal"
#include "mx_directional_light.metal"
#include "mx_spot_light.metal"
kernel void probe(device float3* out [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    LightData l; l.direction = float3(0,0,1); l.color = float3(1); l.position = float3(0); l.intensity = 1; l.decay_rate = 2; l.inner_angle = 0.2; l.outer_angle = 0.5;
    lightshader a, b, c; a.direction = b.direction = c.direction = float3(0,0,1); a.intensity = b.intensity = c.intensity = float3(0);
    mx_point_light(l, float3(0,0,float(i)), a); mx_directional_light(l, float3(0), b); mx_spot_light(l, float3(0,0,float(i)), c);
    out[i] = a.intensity + b.intensity + c.intensity;
}
