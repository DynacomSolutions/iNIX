; ModuleID = 'compute-macos-m40.air'
source_filename = "M:\\\\compute.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-macosx26.0.0"

; Function Attrs: argmemonly mustprogress nofree norecurse nosync nounwind willreturn
define void @add_arrays(float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %0, float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %1, float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %2, i32 noundef %3) local_unnamed_addr #0 {
  %5 = zext i32 %3 to i64
  %6 = getelementptr inbounds float, float addrspace(1)* %0, i64 %5
  %7 = load float, float addrspace(1)* %6, align 4, !tbaa !30, !alias.scope !34, !noalias !37
  %8 = getelementptr inbounds float, float addrspace(1)* %1, i64 %5
  %9 = load float, float addrspace(1)* %8, align 4, !tbaa !30, !alias.scope !40, !noalias !41
  %10 = fadd fast float %9, %7
  %11 = getelementptr inbounds float, float addrspace(1)* %2, i64 %5
  store float %10, float addrspace(1)* %11, align 4, !tbaa !30, !alias.scope !42, !noalias !43
  ret void
}

; Function Attrs: convergent mustprogress nounwind
define void @reduce_sum(float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %0, float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %1, float addrspace(3)* nocapture noundef "air-buffer-no-alias" %2, i32 noundef %3, i32 noundef %4, i32 noundef %5) local_unnamed_addr #1 {
  %7 = mul i32 %5, %4
  %8 = add i32 %7, %3
  %9 = zext i32 %8 to i64
  %10 = getelementptr inbounds float, float addrspace(1)* %0, i64 %9
  %11 = load float, float addrspace(1)* %10, align 4, !tbaa !30, !alias.scope !44, !noalias !47
  %12 = zext i32 %3 to i64
  %13 = getelementptr inbounds float, float addrspace(3)* %2, i64 %12
  store float %11, float addrspace(3)* %13, align 4, !tbaa !30, !alias.scope !50, !noalias !51
  tail call void @air.wg.barrier(i32 2, i32 1) #3
  %14 = icmp ult i32 %5, 2
  br i1 %14, label %.loopexit, label %.preheader

.loopexit:                                        ; preds = %26, %6
  %15 = icmp eq i32 %3, 0
  br i1 %15, label %28, label %32

.preheader:                                       ; preds = %6, %26
  %16 = phi i32 [ %17, %26 ], [ %5, %6 ]
  %17 = lshr i32 %16, 1
  %18 = icmp ugt i32 %17, %3
  br i1 %18, label %19, label %26

19:                                               ; preds = %.preheader
  %20 = add i32 %17, %3
  %21 = zext i32 %20 to i64
  %22 = getelementptr inbounds float, float addrspace(3)* %2, i64 %21
  %23 = load float, float addrspace(3)* %22, align 4, !tbaa !30, !alias.scope !50, !noalias !51
  %24 = load float, float addrspace(3)* %13, align 4, !tbaa !30, !alias.scope !50, !noalias !51
  %25 = fadd fast float %24, %23
  store float %25, float addrspace(3)* %13, align 4, !tbaa !30, !alias.scope !50, !noalias !51
  br label %26

26:                                               ; preds = %19, %.preheader
  tail call void @air.wg.barrier(i32 2, i32 1) #3
  %27 = icmp ult i32 %16, 4
  br i1 %27, label %.loopexit, label %.preheader, !llvm.loop !52

28:                                               ; preds = %.loopexit
  %29 = zext i32 %4 to i64
  %30 = getelementptr inbounds float, float addrspace(1)* %1, i64 %29
  %31 = load float, float addrspace(3)* %2, align 4, !tbaa !30, !alias.scope !50, !noalias !51
  store float %31, float addrspace(1)* %30, align 4, !tbaa !30, !alias.scope !54, !noalias !55
  br label %32

32:                                               ; preds = %28, %.loopexit
  ret void
}

; Function Attrs: convergent mustprogress nounwind willreturn
declare void @air.wg.barrier(i32, i32) local_unnamed_addr #2

attributes #0 = { argmemonly mustprogress nofree norecurse nosync nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { convergent mustprogress nounwind "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #2 = { convergent mustprogress nounwind willreturn }
attributes #3 = { convergent nounwind willreturn }

!air.kernel = !{!0, !7}
!llvm.module.flags = !{!15, !16, !17, !18, !19, !20, !21, !22}
!air.compile_options = !{!23, !24, !25}
!llvm.ident = !{!26}
!air.version = !{!27}
!air.language_version = !{!28}
!air.source_file_name = !{!29}

!0 = !{void (float addrspace(1)*, float addrspace(1)*, float addrspace(1)*, i32)* @add_arrays, !1, !2}
!1 = !{}
!2 = !{!3, !4, !5, !6}
!3 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"a"}
!4 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"b"}
!5 = !{i32 2, !"air.buffer", !"air.location_index", i32 2, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!6 = !{i32 3, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!7 = !{void (float addrspace(1)*, float addrspace(1)*, float addrspace(3)*, i32, i32, i32)* @reduce_sum, !1, !8}
!8 = !{!9, !10, !11, !12, !13, !14}
!9 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"in"}
!10 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!11 = !{i32 2, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 3, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"scratch"}
!12 = !{i32 3, !"air.thread_index_in_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"tid"}
!13 = !{i32 4, !"air.threadgroup_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"gid"}
!14 = !{i32 5, !"air.threads_per_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"n"}
!15 = !{i32 1, !"wchar_size", i32 4}
!16 = !{i32 7, !"frame-pointer", i32 2}
!17 = !{i32 7, !"air.max_device_buffers", i32 31}
!18 = !{i32 7, !"air.max_constant_buffers", i32 31}
!19 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!20 = !{i32 7, !"air.max_textures", i32 128}
!21 = !{i32 7, !"air.max_read_write_textures", i32 8}
!22 = !{i32 7, !"air.max_samplers", i32 16}
!23 = !{!"air.compile.denorms_disable"}
!24 = !{!"air.compile.fast_math_enable"}
!25 = !{!"air.compile.framebuffer_fetch_enable"}
!26 = !{!"Apple metal version 32023.850 (metalfe-custom-windows)"}
!27 = !{i32 2, i32 8, i32 0}
!28 = !{!"Metal", i32 4, i32 0, i32 0}
!29 = !{!"M:\\compute.metal"}
!30 = !{!31, !31, i64 0}
!31 = !{!"float", !32, i64 0}
!32 = !{!"omnipotent char", !33, i64 0}
!33 = !{!"Simple C++ TBAA"}
!34 = !{!35}
!35 = distinct !{!35, !36, !"air-alias-scope-arg(0)"}
!36 = distinct !{!36, !"air-alias-scopes(add_arrays)"}
!37 = !{!38, !39}
!38 = distinct !{!38, !36, !"air-alias-scope-arg(1)"}
!39 = distinct !{!39, !36, !"air-alias-scope-arg(2)"}
!40 = !{!38}
!41 = !{!35, !39}
!42 = !{!39}
!43 = !{!35, !38}
!44 = !{!45}
!45 = distinct !{!45, !46, !"air-alias-scope-arg(0)"}
!46 = distinct !{!46, !"air-alias-scopes(reduce_sum)"}
!47 = !{!48, !49}
!48 = distinct !{!48, !46, !"air-alias-scope-arg(1)"}
!49 = distinct !{!49, !46, !"air-alias-scope-arg(2)"}
!50 = !{!49}
!51 = !{!45, !48}
!52 = distinct !{!52, !53}
!53 = !{!"llvm.loop.mustprogress"}
!54 = !{!48}
!55 = !{!45, !49}
