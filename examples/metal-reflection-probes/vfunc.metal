#include <metal_stdlib>
using namespace metal;
struct R { float4 a; float b; };
vertex float4 v_ret(uint vid [[vertex_id]], constant R &r [[buffer(0)]], device const R *rs [[buffer(1)]], constant float4 *vs [[buffer(2)]]) { return r.a + rs[vid].a + vs[vid]; }
fragment float4 f_tex(float4 p [[position]], texture2d<float> t [[texture(0)]], texture2d<float> t2 [[texture(1)]], sampler s [[sampler(0)]], constant float &k [[buffer(0)]]) { return t.sample(s, p.xy) * k + t2.sample(s, p.xy); }
fragment float4 f_depth(float4 p [[position]], depth2d<float> d [[texture(0)]], sampler s [[sampler(0)]]) { return d.sample(s, p.xy); }
struct MO { float4 position [[position]]; };
using M3 = mesh<MO, void, 3, 1, topology::triangle>;
using M2 = mesh<MO, void, 2, 1, topology::line>;
using M1 = mesh<MO, void, 1, 1, topology::point>;
[[mesh]] void m_tri(M3 m, uint tid [[thread_index_in_threadgroup]]) { if (tid == 0) m.set_primitive_count(1); }
[[mesh]] void m_line(M2 m, uint tid [[thread_index_in_threadgroup]]) { if (tid == 0) m.set_primitive_count(1); }
[[mesh]] void m_pt(M1 m, uint tid [[thread_index_in_threadgroup]]) { if (tid == 0) m.set_primitive_count(1); }
