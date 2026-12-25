; ModuleID = 'labios-appletvos.ll'
source_filename = "<runner-workspace>/examples/ios-ipados-lab/Resources/Lab.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-tvos26.0.0"

; Function Attrs: argmemonly mustprogress nofree norecurse nosync nounwind willreturn writeonly
define void @lab_fill(float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %0, float addrspace(2)* nocapture noundef readonly align 4 dereferenceable(4) "air-buffer-no-alias" %1, i32 noundef %2) local_unnamed_addr #0 {
  %4 = load float, float addrspace(2)* %1, align 4, !tbaa !27, !alias.scope !31, !noalias !34
  %5 = zext i32 %2 to i64
  %6 = getelementptr inbounds float, float addrspace(1)* %0, i64 %5
  store float %4, float addrspace(1)* %6, align 4, !tbaa !27, !alias.scope !34, !noalias !31
  ret void
}

; Function Attrs: mustprogress nofree nosync nounwind readnone willreturn
define <4 x float> @lab_vertex(i32 noundef %0) local_unnamed_addr #1 {
  %2 = alloca [3 x <2 x float>], align 8
  %3 = bitcast [3 x <2 x float>]* %2 to i8*
  call void @llvm.lifetime.start.p0i8(i64 24, i8* nonnull %3) #3
  %4 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 0
  store <2 x float> <float -1.000000e+00, float -1.000000e+00>, <2 x float>* %4, align 8
  %5 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 1
  store <2 x float> <float 3.000000e+00, float -1.000000e+00>, <2 x float>* %5, align 8
  %6 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 2
  store <2 x float> <float -1.000000e+00, float 3.000000e+00>, <2 x float>* %6, align 8
  %7 = zext i32 %0 to i64
  %8 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 %7
  %9 = load <2 x float>, <2 x float>* %8, align 8, !tbaa !36
  %10 = shufflevector <2 x float> %9, <2 x float> poison, <4 x i32> <i32 0, i32 1, i32 undef, i32 undef>
  %11 = shufflevector <4 x float> %10, <4 x float> <float poison, float poison, float 0.000000e+00, float 1.000000e+00>, <4 x i32> <i32 0, i32 1, i32 6, i32 7>
  call void @llvm.lifetime.end.p0i8(i64 24, i8* nonnull %3) #3
  ret <4 x float> %11
}

; Function Attrs: argmemonly nocallback nofree nosync nounwind willreturn
declare void @llvm.lifetime.start.p0i8(i64 immarg, i8* nocapture) #2

; Function Attrs: argmemonly nocallback nofree nosync nounwind willreturn
declare void @llvm.lifetime.end.p0i8(i64 immarg, i8* nocapture) #2

attributes #0 = { argmemonly mustprogress nofree norecurse nosync nounwind willreturn writeonly "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { mustprogress nofree nosync nounwind readnone willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #2 = { argmemonly nocallback nofree nosync nounwind willreturn }
attributes #3 = { nounwind }

!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!air.kernel = !{!9}
!air.vertex = !{!15}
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
!9 = !{void (float addrspace(1)*, float addrspace(2)*, i32)* @lab_fill, !10, !11}
!10 = !{}
!11 = !{!12, !13, !14}
!12 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!13 = !{i32 1, !"air.buffer", !"air.buffer_size", i32 4, !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"value"}
!14 = !{i32 2, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!15 = !{<4 x float> (i32)* @lab_vertex, !16, !18}
!16 = !{!17}
!17 = !{!"air.position", !"air.arg_type_name", !"float4"}
!18 = !{!19}
!19 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"vid"}
!20 = !{!"air.compile.denorms_disable"}
!21 = !{!"air.compile.fast_math_enable"}
!22 = !{!"air.compile.framebuffer_fetch_enable"}
!23 = !{!"Apple metal version 32023.830 (metalfe-32023.830.2)"}
!24 = !{i32 2, i32 8, i32 0}
!25 = !{!"Metal", i32 4, i32 0, i32 0}
!26 = !{!"<runner-workspace>/examples/ios-ipados-lab/Resources/Lab.metal"}
!27 = !{!28, !28, i64 0}
!28 = !{!"float", !29, i64 0}
!29 = !{!"omnipotent char", !30, i64 0}
!30 = !{!"Simple C++ TBAA"}
!31 = !{!32}
!32 = distinct !{!32, !33, !"air-alias-scope-arg(1)"}
!33 = distinct !{!33, !"air-alias-scopes(lab_fill)"}
!34 = !{!35}
!35 = distinct !{!35, !33, !"air-alias-scope-arg(0)"}
!36 = !{!29, !29, i64 0}
