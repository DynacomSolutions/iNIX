#include <metal_stdlib>
using namespace metal;

struct Payload { uint count; };
struct V { float4 position [[position]]; };
using M = mesh<V, void, 3, 1, topology::triangle>;

[[object]] void tri_object(object_data Payload &payload [[payload]], mesh_grid_properties grid, uint tid [[thread_index_in_threadgroup]]) {
    if (tid == 0) {
        payload.count = 3;
        grid.set_threadgroups_per_grid(uint3(1, 1, 1));
    }
}

[[mesh]] void tri_mesh_obj(M m, const object_data Payload &payload [[payload]], uint tid [[thread_index_in_threadgroup]]) {
    if (tid < payload.count) {
        V v; v.position = float4(float(tid) - 1.0, float(tid & 1), 0.0, 1.0);
        m.set_vertex(tid, v);
        m.set_index(tid, tid);
    }
    if (tid == 0) m.set_primitive_count(1);
}

fragment float4 obj_frag() { return float4(1.0); }
