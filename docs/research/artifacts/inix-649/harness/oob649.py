"""oob649.py REPO OUT.metallib: a one-kernel library whose kernel writes and reads back at buffer a + off (off from buffer 1) and stores what it read in buffer 2.
With off far outside every allocation this is the access that page-faults the GPU without bounds containment. Written as AIR text, assembled with llvm-as, packed as an MTLB."""
import os, subprocess, sys
sys.path.insert(0, os.path.join(sys.argv[1], "scripts", "appletools")); import metal
LL = """target triple = "air64_v28-apple-macosx26.0.0"
define void @oob(ptr addrspace(1) %0, ptr addrspace(2) %1, ptr addrspace(1) %2) {
  %o = load i64, ptr addrspace(2) %1, align 8
  %p = getelementptr i8, ptr addrspace(1) %0, i64 %o
  store i32 12648430, ptr addrspace(1) %p, align 4
  %v = load volatile i32, ptr addrspace(1) %p, align 4
  store i32 %v, ptr addrspace(1) %2, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @oob, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"a"}
!4 = !{i32 1, !"air.buffer", !"air.buffer_size", i32 8, !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 8, !"air.arg_name", !"off"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 2, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"out"}
"""
bc = subprocess.run(["llvm-as", "-o", "-", "-"], input=LL.encode(), capture_output=True, check=True).stdout
open(sys.argv[2], "wb").write(metal.pack(metal.wrap(bc), "oob"))
