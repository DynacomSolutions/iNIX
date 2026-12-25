; ModuleID = 'mesh-appletvos.ll'
source_filename = "<runner-workspace>/examples/metal-wine-corpus/mesh.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-tvos26.0.0"

%struct._mesh_t = type opaque

; Function Attrs: mustprogress nounwind willreturn
define void @tri_mesh(%struct._mesh_t addrspace(7)* %0, i32 noundef %1) local_unnamed_addr #0 {
  %3 = icmp ult i32 %1, 3
  br i1 %3, label %4, label %12

4:                                                ; preds = %2
  %5 = tail call fast float @air.convert.f.f32.u.i32(i32 %1) #4
  %6 = fadd fast float %5, -1.000000e+00
  %7 = and i32 %1, 1
  %8 = tail call fast float @air.convert.f.f32.u.i32(i32 %7) #4
  %9 = insertelement <4 x float> <float poison, float poison, float 0.000000e+00, float 1.000000e+00>, float %6, i64 0
  %10 = insertelement <4 x float> %9, float %8, i64 1
  tail call void @air.set_position_mesh(%struct._mesh_t addrspace(7)* nocapture %0, i32 %1, <4 x float> %10) #5
  %11 = trunc i32 %1 to i8
  tail call void @air.set_index_mesh(%struct._mesh_t addrspace(7)* nocapture %0, i32 %1, i8 %11) #5
  br label %12

12:                                               ; preds = %4, %2
  %13 = icmp eq i32 %1, 0
  br i1 %13, label %14, label %15

14:                                               ; preds = %12
  tail call void @air.set_primitive_count_mesh(%struct._mesh_t addrspace(7)* nocapture %0, i32 1) #5
  br label %15

15:                                               ; preds = %14, %12
  ret void
}

; Function Attrs: mustprogress nofree nosync nounwind readnone willreturn
declare float @air.convert.f.f32.u.i32(i32) local_unnamed_addr #1

; Function Attrs: mustprogress nofree norecurse nosync nounwind readnone willreturn
define <4 x float> @mesh_frag() local_unnamed_addr #2 {
  ret <4 x float> <float 1.000000e+00, float 1.000000e+00, float 1.000000e+00, float 1.000000e+00>
}

; Function Attrs: argmemonly mustprogress nounwind willreturn
declare void @air.set_position_mesh(%struct._mesh_t addrspace(7)* nocapture, i32, <4 x float>) local_unnamed_addr #3

; Function Attrs: argmemonly mustprogress nounwind willreturn
declare void @air.set_index_mesh(%struct._mesh_t addrspace(7)* nocapture, i32, i8) local_unnamed_addr #3

; Function Attrs: argmemonly mustprogress nounwind willreturn
declare void @air.set_primitive_count_mesh(%struct._mesh_t addrspace(7)* nocapture, i32) local_unnamed_addr #3

attributes #0 = { mustprogress nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { mustprogress nofree nosync nounwind readnone willreturn }
attributes #2 = { mustprogress nofree norecurse nosync nounwind readnone willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #3 = { argmemonly mustprogress nounwind willreturn }
attributes #4 = { nounwind readnone willreturn }
attributes #5 = { argmemonly nounwind willreturn }

!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!air.mesh = !{!9}
!air.fragment = !{!17}
!air.compile_options = !{!20, !21, !22}
!llvm.ident = !{!23}
!air.version = !{!24}
!air.language_version = !{!25}
!air.source_file_name = !{!26}

!0 = !{i32 2, !"SDK Version", [2 x i32] [i32 26, i32 0]}
!1 = !{i32 1, !"wchar_size", i32 4}
!2 = !{i32 7, !"frame-pointer", i32 2}
!3 = !{i32 7, !"air.max_device_buffers", i32 31}
!4 = !{i32 7, !"air.max_constant_buffers", i32 31}
!5 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!6 = !{i32 7, !"air.max_textures", i32 128}
!7 = !{i32 7, !"air.max_read_write_textures", i32 8}
!8 = !{i32 7, !"air.max_samplers", i32 16}
!9 = !{void (%struct._mesh_t addrspace(7)*, i32)* @tri_mesh, !10, !11}
!10 = !{}
!11 = !{!12, !16}
!12 = !{i32 0, !"air.mesh", !13, !"air.arg_type_name", !"mesh<V, void, 3, 1, triangle>", !"air.arg_name", !"m"}
!13 = !{!"air.mesh_type_info", !14, !10, i32 3, i32 1, !"air.triangle"}
!14 = !{!15}
!15 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!16 = !{i32 1, !"air.thread_index_in_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"tid"}
!17 = !{<4 x float> ()* @mesh_frag, !18, !10}
!18 = !{!19}
!19 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!20 = !{!"air.compile.denorms_disable"}
!21 = !{!"air.compile.fast_math_enable"}
!22 = !{!"air.compile.framebuffer_fetch_enable"}
!23 = !{!"Apple metal version 32023.830 (metalfe-32023.830.2)"}
!24 = !{i32 2, i32 8, i32 0}
!25 = !{!"Metal", i32 4, i32 0, i32 0}
!26 = !{!"<runner-workspace>/examples/metal-wine-corpus/mesh.metal"}
