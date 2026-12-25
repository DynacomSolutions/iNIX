; ModuleID = 'compute-appletvos.ll'
source_filename = "<runner-workspace>/examples/metal-wine-corpus/compute.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-tvos26.0.0"

; Function Attrs: argmemonly mustprogress nofree norecurse nosync nounwind willreturn
define void @add_arrays(float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %0, float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %1, float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %2, i32 noundef %3) local_unnamed_addr #0 {
  %5 = zext i32 %3 to i64
  %6 = getelementptr inbounds float, float addrspace(1)* %0, i64 %5
  %7 = load float, float addrspace(1)* %6, align 4, !tbaa !31, !alias.scope !35, !noalias !38
  %8 = getelementptr inbounds float, float addrspace(1)* %1, i64 %5
  %9 = load float, float addrspace(1)* %8, align 4, !tbaa !31, !alias.scope !41, !noalias !42
  %10 = fadd fast float %9, %7
  %11 = getelementptr inbounds float, float addrspace(1)* %2, i64 %5
  store float %10, float addrspace(1)* %11, align 4, !tbaa !31, !alias.scope !43, !noalias !44
  ret void
}

; Function Attrs: convergent mustprogress nounwind
define void @reduce_sum(float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %0, float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %1, float addrspace(3)* nocapture noundef "air-buffer-no-alias" %2, i32 noundef %3, i32 noundef %4, i32 noundef %5) local_unnamed_addr #1 {
  %7 = mul i32 %5, %4
  %8 = add i32 %7, %3
  %9 = zext i32 %8 to i64
  %10 = getelementptr inbounds float, float addrspace(1)* %0, i64 %9
  %11 = load float, float addrspace(1)* %10, align 4, !tbaa !31, !alias.scope !45, !noalias !48
  %12 = zext i32 %3 to i64
  %13 = getelementptr inbounds float, float addrspace(3)* %2, i64 %12
  store float %11, float addrspace(3)* %13, align 4, !tbaa !31, !alias.scope !51, !noalias !52
  tail call void @air.wg.barrier(i32 2, i32 1) #3
  %14 = icmp ult i32 %5, 2
  br i1 %14, label %15, label %17

15:                                               ; preds = %28, %6
  %16 = icmp eq i32 %3, 0
  br i1 %16, label %30, label %34

17:                                               ; preds = %28, %6
  %18 = phi i32 [ %19, %28 ], [ %5, %6 ]
  %19 = lshr i32 %18, 1
  %20 = icmp ugt i32 %19, %3
  br i1 %20, label %21, label %28

21:                                               ; preds = %17
  %22 = add i32 %19, %3
  %23 = zext i32 %22 to i64
  %24 = getelementptr inbounds float, float addrspace(3)* %2, i64 %23
  %25 = load float, float addrspace(3)* %24, align 4, !tbaa !31, !alias.scope !51, !noalias !52
  %26 = load float, float addrspace(3)* %13, align 4, !tbaa !31, !alias.scope !51, !noalias !52
  %27 = fadd fast float %26, %25
  store float %27, float addrspace(3)* %13, align 4, !tbaa !31, !alias.scope !51, !noalias !52
  br label %28

28:                                               ; preds = %21, %17
  tail call void @air.wg.barrier(i32 2, i32 1) #3
  %29 = icmp ult i32 %18, 4
  br i1 %29, label %15, label %17, !llvm.loop !53

30:                                               ; preds = %15
  %31 = zext i32 %4 to i64
  %32 = getelementptr inbounds float, float addrspace(1)* %1, i64 %31
  %33 = load float, float addrspace(3)* %2, align 4, !tbaa !31, !alias.scope !51, !noalias !52
  store float %33, float addrspace(1)* %32, align 4, !tbaa !31, !alias.scope !55, !noalias !56
  br label %34

34:                                               ; preds = %30, %15
  ret void
}

; Function Attrs: convergent mustprogress nounwind willreturn
declare void @air.wg.barrier(i32, i32) local_unnamed_addr #2

attributes #0 = { argmemonly mustprogress nofree norecurse nosync nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { convergent mustprogress nounwind "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #2 = { convergent mustprogress nounwind willreturn }
attributes #3 = { convergent nounwind willreturn }

!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!air.kernel = !{!9, !16}
!air.compile_options = !{!24, !25, !26}
!llvm.ident = !{!27}
!air.version = !{!28}
!air.language_version = !{!29}
!air.source_file_name = !{!30}

!0 = !{i32 2, !"SDK Version", [2 x i32] [i32 26, i32 0]}
!1 = !{i32 1, !"wchar_size", i32 4}
!2 = !{i32 7, !"frame-pointer", i32 2}
!3 = !{i32 7, !"air.max_device_buffers", i32 31}
!4 = !{i32 7, !"air.max_constant_buffers", i32 31}
!5 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!6 = !{i32 7, !"air.max_textures", i32 128}
!7 = !{i32 7, !"air.max_read_write_textures", i32 8}
!8 = !{i32 7, !"air.max_samplers", i32 16}
!9 = !{void (float addrspace(1)*, float addrspace(1)*, float addrspace(1)*, i32)* @add_arrays, !10, !11}
!10 = !{}
!11 = !{!12, !13, !14, !15}
!12 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"a"}
!13 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"b"}
!14 = !{i32 2, !"air.buffer", !"air.location_index", i32 2, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!15 = !{i32 3, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!16 = !{void (float addrspace(1)*, float addrspace(1)*, float addrspace(3)*, i32, i32, i32)* @reduce_sum, !10, !17}
!17 = !{!18, !19, !20, !21, !22, !23}
!18 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"in"}
!19 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!20 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"scratch"}
!21 = !{i32 3, !"air.thread_index_in_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"tid"}
!22 = !{i32 4, !"air.threadgroup_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"gid"}
!23 = !{i32 5, !"air.threads_per_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"n"}
!24 = !{!"air.compile.denorms_disable"}
!25 = !{!"air.compile.fast_math_enable"}
!26 = !{!"air.compile.framebuffer_fetch_enable"}
!27 = !{!"Apple metal version 32023.830 (metalfe-32023.830.2)"}
!28 = !{i32 2, i32 8, i32 0}
!29 = !{!"Metal", i32 4, i32 0, i32 0}
!30 = !{!"<runner-workspace>/examples/metal-wine-corpus/compute.metal"}
!31 = !{!32, !32, i64 0}
!32 = !{!"float", !33, i64 0}
!33 = !{!"omnipotent char", !34, i64 0}
!34 = !{!"Simple C++ TBAA"}
!35 = !{!36}
!36 = distinct !{!36, !37, !"air-alias-scope-arg(0)"}
!37 = distinct !{!37, !"air-alias-scopes(add_arrays)"}
!38 = !{!39, !40}
!39 = distinct !{!39, !37, !"air-alias-scope-arg(1)"}
!40 = distinct !{!40, !37, !"air-alias-scope-arg(2)"}
!41 = !{!39}
!42 = !{!36, !40}
!43 = !{!40}
!44 = !{!36, !39}
!45 = !{!46}
!46 = distinct !{!46, !47, !"air-alias-scope-arg(0)"}
!47 = distinct !{!47, !"air-alias-scopes(reduce_sum)"}
!48 = !{!49, !50}
!49 = distinct !{!49, !47, !"air-alias-scope-arg(1)"}
!50 = distinct !{!50, !47, !"air-alias-scope-arg(2)"}
!51 = !{!50}
!52 = !{!46, !49}
!53 = distinct !{!53, !54}
!54 = !{!"llvm.loop.mustprogress"}
!55 = !{!49}
!56 = !{!46, !50}
