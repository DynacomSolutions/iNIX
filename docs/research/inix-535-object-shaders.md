# 4.INIX-535: [[object]] shaders

Verdict: an object function with a one-member payload, a mesh grid and `set_threadgroups_per_grid`, and the mesh function that reads that payload, are now compiled by the Linux front end, and the libraries are byte-equal to Xcode 26.0 and 27.0 on all seven platforms (14 of 14), by both routes: the Wine-free writer of 4.INIX-534 and the Apple-tool route of 4.INIX-532. Any other object or payload shape is refused.

Evidence: new corpus file `examples/metal-wine-corpus/object.metal` (`tri_object`, `tri_mesh_obj`, `obj_frag`); Mac oracle runs 40874377795 (Xcode 26.0) and 40874382937 (Xcode 27.0) of `scripts/metal-wine/oracle532.sh` with the `object-*` cases of `cases-532-x26.json`/`-x27.json`; the 14 `object-<platform>.air` and `.metallib` files in `docs/research/artifacts/inix-532/oracle-xcode26/` and `-xcode27/`, and `metal-opt` text of the macOS output in `text-xcode26/` and `text-xcode27/`. `bytes_534.py`: "208 of 208 metallib files byte-equal" (the 194 of 4.INIX-534 plus these 14).

## What the oracle shows

- The module lists `!air.object`, `!air.mesh` and `!air.fragment` in source order; the library holds `obj_frag` (fragment), `tri_mesh_obj` (mesh, type 7) and `tri_object` (type 8). The library orders kernel, vertex, fragment, mesh, object functions as before, each by its MTLFunctionType class.
- The payload is a pointer in address space 6 (`%struct.Payload addrspace(6)*`); in the object function it is `nocapture noundef writeonly align 4 dereferenceable(4)`, in the mesh function `readonly`. The mesh grid is `%struct._mesh_grid_properties_t addrspace(3)*`; its only use is `air.set_threadgroups_per_grid_mesh_properties(grid, <3 x i32>)`. The object function's minimum legal vector width is 96 (the `<3 x i32>`), the mesh function's 128.
- Metadata: `air.payload` with `air.struct_type_info` `{offset 0, size 4, 0, "uint", "count"}`, the arg `air.mesh_grid_properties`, and struct-path TBAA (`_ZTS7Payload`) for the payload member.
- Between Xcode 26.0 and 27.0 only the known differences appear: SDK flag, ident, and for iOS, tvOS and visionOS the v29 / AIR 2.9 / Metal 4.1 header; the object shapes themselves are identical.

## Front end

`mslparse.py` reads `[[object]]`, `object_data`, `uint3` and `mesh_grid_properties`. `msl.py` adds `lower_object` (`if (tid == 0) { payload.count = N; grid.set_threadgroups_per_grid(uint3(x, y, z)); }`) and `lower_mesh_payload` (the mesh shape of `mesh.metal` with `tid < payload.count`). The writer needed no new record kinds: the `<3 x i32>` constant, the named struct types and the extra declaration were already covered by 4.INIX-534.

## Refused

A payload with more than one member or a non-uint member, a mutable payload in the mesh function, an object function with other control flow or no grid, grid dimensions that are not constants, object functions in a library without a mesh function using the payload is not checked: it compiles (the shapes are checked per function). Tests: `selftest.py` `LinuxFrontEnd532.test_object_shaders` (five refusals, the metadata order, the 6-address-space payload, v29 on iOS 27).

## Gaps

- One payload shape (one `uint` member), one object body, a triangle mesh with one primitive. A larger payload or a data-dependent grid size has no oracle.
- Not loaded on a runtime: the VM's paravirtual GPU crashes on mesh draws and the simulator has no mesh pipelines (4.INIX-533), so the object pipeline's pipeline-state creation was not run either; there is no hardware (no row).
