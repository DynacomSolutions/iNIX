#include <metal_stdlib>
using namespace metal;
struct L1 { float4 position [[position]]; uint layer [[render_target_array_index]]; };
struct L2 { float4 position [[position]]; uint vp [[viewport_array_index]]; };
struct L3 { float4 position [[position]]; uint layer [[render_target_array_index]]; uint vp [[viewport_array_index]]; };
struct L4 { float4 position [[position]]; float ps [[point_size]]; };
struct L5 { float4 position [[position]]; float cd [[clip_distance]][2]; };
struct L6 { float4 position [[position]]; ushort layer [[render_target_array_index]]; ushort vp [[viewport_array_index]]; };
vertex L1 v_l1(uint vid [[vertex_id]]) { L1 o; o.position = float4(vid); o.layer = 1; return o; }
vertex L2 v_l2(uint vid [[vertex_id]]) { L2 o; o.position = float4(vid); o.vp = 1; return o; }
vertex L3 v_l3(uint vid [[vertex_id]]) { L3 o; o.position = float4(vid); o.layer = 1; o.vp = 1; return o; }
vertex L4 v_l4(uint vid [[vertex_id]]) { L4 o; o.position = float4(vid); o.ps = 1; return o; }
vertex L5 v_l5(uint vid [[vertex_id]]) { L5 o; o.position = float4(vid); o.cd[0] = 1; o.cd[1] = 1; return o; }
vertex L6 v_l6(uint vid [[vertex_id]]) { L6 o; o.position = float4(vid); o.layer = 1; o.vp = 1; return o; }
