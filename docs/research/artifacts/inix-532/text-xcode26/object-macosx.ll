; ModuleID = 'object-macosx.ll'
source_filename = "<runner-workspace>/examples/metal-wine-corpus/object.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-macosx26.0.0"

%struct.Payload = type { i32 }
%struct._mesh_grid_properties_t = type opaque
%struct._mesh_t = type opaque

; Function Attrs: mustprogress nounwind willreturn
define void @tri_object(%struct.Payload addrspace(6)* nocapture noundef writeonly align 4 dereferenceable(4) %0, %struct._mesh_grid_properties_t addrspace(3)* %1, i32 noundef %2) local_unnamed_addr #0 {
  %4 = icmp eq i32 %2, 0
  br i1 %4, label %5, label %7

5:                                                ; preds = %3
  %6 = getelementptr inbounds %struct.Payload, %struct.Payload addrspace(6)* %0, i64 0, i32 0
  store i32 3, i32 addrspace(6)* %6, align 4, !tbaa !33
  tail call void @air.set_threadgroups_per_grid_mesh_properties(%struct._mesh_grid_properties_t addrspace(3)* nocapture %1, <3 x i32> <i32 1, i32 1, i32 1>) #5
  br label %7

7:                                                ; preds = %5, %3
  ret void
}

; Function Attrs: mustprogress nounwind willreturn
define void @tri_mesh_obj(%struct._mesh_t addrspace(7)* %0, %struct.Payload addrspace(6)* nocapture noundef readonly align 4 dereferenceable(4) %1, i32 noundef %2) local_unnamed_addr #1 {
  %4 = getelementptr inbounds %struct.Payload, %struct.Payload addrspace(6)* %1, i64 0, i32 0
  %5 = load i32, i32 addrspace(6)* %4, align 4, !tbaa !33
  %6 = icmp ugt i32 %5, %2
  br i1 %6, label %7, label %15

7:                                                ; preds = %3
  %8 = tail call fast float @air.convert.f.f32.u.i32(i32 %2) #6
  %9 = fadd fast float %8, -1.000000e+00
  %10 = and i32 %2, 1
  %11 = tail call fast float @air.convert.f.f32.u.i32(i32 %10) #6
  %12 = insertelement <4 x float> <float poison, float poison, float 0.000000e+00, float 1.000000e+00>, float %9, i64 0
  %13 = insertelement <4 x float> %12, float %11, i64 1
  tail call void @air.set_position_mesh(%struct._mesh_t addrspace(7)* nocapture %0, i32 %2, <4 x float> %13) #5
  %14 = trunc i32 %2 to i8
  tail call void @air.set_index_mesh(%struct._mesh_t addrspace(7)* nocapture %0, i32 %2, i8 %14) #5
  br label %15

15:                                               ; preds = %7, %3
  %16 = icmp eq i32 %2, 0
  br i1 %16, label %17, label %18

17:                                               ; preds = %15
  tail call void @air.set_primitive_count_mesh(%struct._mesh_t addrspace(7)* nocapture %0, i32 1) #5
  br label %18

18:                                               ; preds = %17, %15
  ret void
}

; Function Attrs: mustprogress nofree nosync nounwind readnone willreturn
declare float @air.convert.f.f32.u.i32(i32) local_unnamed_addr #2

; Function Attrs: mustprogress nofree norecurse nosync nounwind readnone willreturn
define <4 x float> @obj_frag() local_unnamed_addr #3 {
  ret <4 x float> <float 1.000000e+00, float 1.000000e+00, float 1.000000e+00, float 1.000000e+00>
}

; Function Attrs: argmemonly mustprogress nounwind willreturn
declare void @air.set_threadgroups_per_grid_mesh_properties(%struct._mesh_grid_properties_t addrspace(3)* nocapture, <3 x i32>) local_unnamed_addr #4

; Function Attrs: argmemonly mustprogress nounwind willreturn
declare void @air.set_position_mesh(%struct._mesh_t addrspace(7)* nocapture, i32, <4 x float>) local_unnamed_addr #4

; Function Attrs: argmemonly mustprogress nounwind willreturn
declare void @air.set_index_mesh(%struct._mesh_t addrspace(7)* nocapture, i32, i8) local_unnamed_addr #4

; Function Attrs: argmemonly mustprogress nounwind willreturn
declare void @air.set_primitive_count_mesh(%struct._mesh_t addrspace(7)* nocapture, i32) local_unnamed_addr #4

attributes #0 = { mustprogress nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="96" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { mustprogress nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #2 = { mustprogress nofree nosync nounwind readnone willreturn }
attributes #3 = { mustprogress nofree norecurse nosync nounwind readnone willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #4 = { argmemonly mustprogress nounwind willreturn }
attributes #5 = { argmemonly nounwind willreturn }
attributes #6 = { nounwind readnone willreturn }

!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!air.object = !{!9}
!air.mesh = !{!16}
!air.fragment = !{!23}
!air.compile_options = !{!26, !27, !28}
!llvm.ident = !{!29}
!air.version = !{!30}
!air.language_version = !{!31}
!air.source_file_name = !{!32}

!0 = !{i32 2, !"SDK Version", [2 x i32] [i32 26, i32 0]}
!1 = !{i32 1, !"wchar_size", i32 4}
!2 = !{i32 7, !"frame-pointer", i32 2}
!3 = !{i32 7, !"air.max_device_buffers", i32 31}
!4 = !{i32 7, !"air.max_constant_buffers", i32 31}
!5 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!6 = !{i32 7, !"air.max_textures", i32 128}
!7 = !{i32 7, !"air.max_read_write_textures", i32 8}
!8 = !{i32 7, !"air.max_samplers", i32 16}
!9 = !{void (%struct.Payload addrspace(6)*, %struct._mesh_grid_properties_t addrspace(3)*, i32)* @tri_object, !10, !11}
!10 = !{}
!11 = !{!12, !14, !15}
!12 = !{i32 0, !"air.payload", !"air.struct_type_info", !13, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"Payload", !"air.arg_name", !"payload"}
!13 = !{i32 0, i32 4, i32 0, !"uint", !"count"}
!14 = !{i32 1, !"air.mesh_grid_properties", !"air.arg_type_name", !"mesh_grid_properties", !"air.arg_name", !"grid"}
!15 = !{i32 2, !"air.thread_index_in_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"tid"}
!16 = !{void (%struct._mesh_t addrspace(7)*, %struct.Payload addrspace(6)*, i32)* @tri_mesh_obj, !10, !17}
!17 = !{!18, !22, !15}
!18 = !{i32 0, !"air.mesh", !19, !"air.arg_type_name", !"mesh<V, void, 3, 1, triangle>", !"air.arg_name", !"m"}
!19 = !{!"air.mesh_type_info", !20, !10, i32 3, i32 1, !"air.triangle"}
!20 = !{!21}
!21 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!22 = !{i32 1, !"air.payload", !"air.struct_type_info", !13, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"Payload", !"air.arg_name", !"payload"}
!23 = !{<4 x float> ()* @obj_frag, !24, !10}
!24 = !{!25}
!25 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!26 = !{!"air.compile.denorms_disable"}
!27 = !{!"air.compile.fast_math_enable"}
!28 = !{!"air.compile.framebuffer_fetch_enable"}
!29 = !{!"Apple metal version 32023.830 (metalfe-32023.830.2)"}
!30 = !{i32 2, i32 8, i32 0}
!31 = !{!"Metal", i32 4, i32 0, i32 0}
!32 = !{!"<runner-workspace>/examples/metal-wine-corpus/object.metal"}
!33 = !{!34, !35, i64 0}
!34 = !{!"_ZTS7Payload", !35, i64 0}
!35 = !{!"int", !36, i64 0}
!36 = !{!"omnipotent char", !37, i64 0}
!37 = !{!"Simple C++ TBAA"}
