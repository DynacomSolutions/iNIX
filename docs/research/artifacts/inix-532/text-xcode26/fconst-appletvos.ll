; ModuleID = 'fconst-appletvos.ll'
source_filename = "<runner-workspace>/examples/metal-wine-corpus/fconst.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-tvos26.0.0"

@_ZL7useBias = internal unnamed_addr addrspace(2) global i8 undef, align 1
@_Z7useBias.MTL_FC_INIT_0_b = linkonce_odr hidden local_unnamed_addr addrspace(2) externally_initialized constant i8 undef, section "air.fc_initializer", align 1
@_ZL4gain = internal unnamed_addr addrspace(2) global float undef, align 4
@_Z4gain.MTL_FC_INIT_1_f = linkonce_odr hidden local_unnamed_addr addrspace(2) externally_initialized constant float undef, section "air.fc_initializer", align 4
@llvm.global_ctors = appending global [1 x { i32, void ()*, i8* }] [{ i32, void ()*, i8* } { i32 65535, void ()* @_GLOBAL__sub_I_fconst.metal, i8* null }]

; Function Attrs: mustprogress nofree norecurse nosync nounwind willreturn
define void @scaled(float addrspace(1)* nocapture noundef "air-buffer-no-alias" %0, i32 noundef %1) local_unnamed_addr #0 {
  %3 = zext i32 %1 to i64
  %4 = getelementptr inbounds float, float addrspace(1)* %0, i64 %3
  %5 = load float, float addrspace(1)* %4, align 4, !tbaa !23, !alias.scope !27
  %6 = load float, float addrspace(2)* @_ZL4gain, align 4, !tbaa !23
  %7 = fmul fast float %6, %5
  %8 = load i8, i8 addrspace(2)* @_ZL7useBias, align 1, !tbaa !30, !range !32
  %9 = icmp eq i8 %8, 0
  %10 = fadd fast float %7, 1.000000e+00
  %11 = select i1 %9, float %7, float %10
  store float %11, float addrspace(1)* %4, align 4, !tbaa !23, !alias.scope !27
  ret void
}

; Function Attrs: mustprogress nofree norecurse nosync nounwind willreturn writeonly
define internal void @_GLOBAL__sub_I_fconst.metal() #1 section "air.static_init" {
  %1 = load i8, i8 addrspace(2)* @_Z7useBias.MTL_FC_INIT_0_b, align 1, !tbaa !30, !range !32
  store i8 %1, i8 addrspace(2)* @_ZL7useBias, align 1, !tbaa !30
  %2 = load float, float addrspace(2)* @_Z4gain.MTL_FC_INIT_1_f, align 4, !tbaa !23
  store float %2, float addrspace(2)* @_ZL4gain, align 4, !tbaa !23
  ret void
}

attributes #0 = { mustprogress nofree norecurse nosync nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { mustprogress nofree norecurse nosync nounwind willreturn writeonly "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }

!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!air.kernel = !{!9}
!air.compile_options = !{!14, !15, !16}
!air.function_constants = !{!17, !18}
!llvm.ident = !{!19}
!air.version = !{!20}
!air.language_version = !{!21}
!air.source_file_name = !{!22}

!0 = !{i32 2, !"SDK Version", [2 x i32] [i32 26, i32 0]}
!1 = !{i32 1, !"wchar_size", i32 4}
!2 = !{i32 7, !"frame-pointer", i32 2}
!3 = !{i32 7, !"air.max_device_buffers", i32 31}
!4 = !{i32 7, !"air.max_constant_buffers", i32 31}
!5 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!6 = !{i32 7, !"air.max_textures", i32 128}
!7 = !{i32 7, !"air.max_read_write_textures", i32 8}
!8 = !{i32 7, !"air.max_samplers", i32 16}
!9 = !{void (float addrspace(1)*, i32)* @scaled, !10, !11}
!10 = !{}
!11 = !{!12, !13}
!12 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"io"}
!13 = !{i32 1, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!14 = !{!"air.compile.denorms_disable"}
!15 = !{!"air.compile.fast_math_enable"}
!16 = !{!"air.compile.framebuffer_fetch_enable"}
!17 = !{i8 addrspace(2)* @_Z7useBias.MTL_FC_INIT_0_b, !"bool", !"useBias", i32 0}
!18 = !{float addrspace(2)* @_Z4gain.MTL_FC_INIT_1_f, !"float", !"gain", i32 1}
!19 = !{!"Apple metal version 32023.830 (metalfe-32023.830.2)"}
!20 = !{i32 2, i32 8, i32 0}
!21 = !{!"Metal", i32 4, i32 0, i32 0}
!22 = !{!"<runner-workspace>/examples/metal-wine-corpus/fconst.metal"}
!23 = !{!24, !24, i64 0}
!24 = !{!"float", !25, i64 0}
!25 = !{!"omnipotent char", !26, i64 0}
!26 = !{!"Simple C++ TBAA"}
!27 = !{!28}
!28 = distinct !{!28, !29, !"air-alias-scope-arg(0)"}
!29 = distinct !{!29, !"air-alias-scopes(scaled)"}
!30 = !{!31, !31, i64 0}
!31 = !{!"bool", !25, i64 0}
!32 = !{i8 0, i8 2}
