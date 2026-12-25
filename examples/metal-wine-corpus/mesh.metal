#include <metal_stdlib>
using namespace metal;

struct V { float4 position [[position]]; };
struct P { uint dummy; };
using M = mesh<V, void, 3, 1, topology::triangle>;

[[mesh]] void tri_mesh(M m, uint tid [[thread_index_in_threadgroup]]) {
    if (tid < 3) {
        V v; v.position = float4(float(tid) - 1.0, float(tid & 1), 0.0, 1.0);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1);
}

fragment float4 mesh_frag() { return float4(1.0); }
