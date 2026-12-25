"""gather649.py REPO OUT.metallib: the worst case for the clamp, a kernel that only loads from a small cached buffer. out[i] = sum over k < 256 of a[(7 i + 13 k) & 4095]."""
import os, subprocess, sys
sys.path.insert(0, os.path.join(sys.argv[1], "scripts", "appletools")); import metal
LL = """target triple = "air64_v28-apple-macosx26.0.0"
define void @gather(ptr addrspace(1) %a, ptr addrspace(1) %out, i32 %gid) {
entry:
  %g7 = mul i32 %gid, 7
  br label %loop
loop:
  %k = phi i32 [ 0, %entry ], [ %k1, %loop ]
  %s = phi float [ 0.0, %entry ], [ %s1, %loop ]
  %k13 = mul i32 %k, 13
  %t = add i32 %g7, %k13
  %i = and i32 %t, 4095
  %i64 = zext i32 %i to i64
  %p = getelementptr inbounds float, ptr addrspace(1) %a, i64 %i64
  %v = load float, ptr addrspace(1) %p, align 4
  %s1 = fadd float %s, %v
  %k1 = add i32 %k, 1
  %c = icmp ult i32 %k1, 256
  br i1 %c, label %loop, label %done
done:
  %o64 = zext i32 %gid to i64
  %q = getelementptr inbounds float, ptr addrspace(1) %out, i64 %o64
  store float %s1, ptr addrspace(1) %q, align 4
  ret void
}
!air.kernel = !{!0}
!0 = !{ptr @gather, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"a"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_name", !"out"}
!5 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"gid"}
"""
bc = subprocess.run(["llvm-as", "-o", "-", "-"], input=LL.encode(), capture_output=True, check=True).stdout
open(sys.argv[2], "wb").write(metal.pack(metal.wrap(bc), "gather"))
