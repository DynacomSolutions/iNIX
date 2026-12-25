; ModuleID = 'argbuf-appletvos.ll'
source_filename = "<runner-workspace>/examples/metal-wine-corpus/argbuf.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-tvos26.0.0"

%struct.Args = type { float addrspace(1)*, float addrspace(2)*, %"struct.metal::texture2d" }
%"struct.metal::texture2d" = type { %struct._texture_2d_t addrspace(1)* }
%struct._texture_2d_t = type opaque
%struct._sampler_t = type opaque

; Function Attrs: mustprogress nofree nounwind willreturn
define void @use_args(%struct.Args addrspace(1)* nocapture noundef readonly align 8 dereferenceable(24) "air-buffer-no-alias" %0, <2 x i32> noundef %1, i32 noundef %2) local_unnamed_addr #0 {
  %4 = getelementptr inbounds %struct.Args, %struct.Args addrspace(1)* %0, i64 0, i32 2, i32 0
  %5 = load %struct._texture_2d_t addrspace(1)*, %struct._texture_2d_t addrspace(1)* addrspace(1)* %4, align 8, !tbaa !26, !alias.scope !31
  %6 = tail call %struct._sampler_t addrspace(2)* @air.get_read_sampler() #3
  %7 = tail call { <4 x float>, i8 } @air.read_texture_2d.v4f32(%struct._texture_2d_t addrspace(1)* nocapture readonly %5, %struct._sampler_t addrspace(2)* %6, <2 x i32> %1, <2 x i32> zeroinitializer, i32 0, i32 1) #4
  %8 = extractvalue { <4 x float>, i8 } %7, 0
  %9 = extractelement <4 x float> %8, i64 0
  %10 = getelementptr inbounds %struct.Args, %struct.Args addrspace(1)* %0, i64 0, i32 1
  %11 = load float addrspace(2)*, float addrspace(2)* addrspace(1)* %10, align 8, !tbaa !34, !alias.scope !31
  %12 = load float, float addrspace(2)* %11, align 4, !tbaa !37
  %13 = fmul fast float %9, %12
  %14 = getelementptr inbounds %struct.Args, %struct.Args addrspace(1)* %0, i64 0, i32 0
  %15 = load float addrspace(1)*, float addrspace(1)* addrspace(1)* %14, align 8, !tbaa !39, !alias.scope !31
  %16 = zext i32 %2 to i64
  %17 = getelementptr inbounds float, float addrspace(1)* %15, i64 %16
  store float %13, float addrspace(1)* %17, align 4, !tbaa !37
  ret void
}

; Function Attrs: inaccessiblememonly mustprogress nofree nounwind readonly willreturn
declare %struct._sampler_t addrspace(2)* @air.get_read_sampler() local_unnamed_addr #1

; Function Attrs: argmemonly mustprogress nofree nounwind readonly willreturn
declare { <4 x float>, i8 } @air.read_texture_2d.v4f32(%struct._texture_2d_t addrspace(1)* nocapture readonly, %struct._sampler_t addrspace(2)*, <2 x i32>, <2 x i32>, i32, i32) local_unnamed_addr #2

attributes #0 = { mustprogress nofree nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { inaccessiblememonly mustprogress nofree nounwind readonly willreturn }
attributes #2 = { argmemonly mustprogress nofree nounwind readonly willreturn }
attributes #3 = { inaccessiblememonly nounwind readonly willreturn }
attributes #4 = { argmemonly nounwind readonly willreturn }

!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!air.kernel = !{!9}
!air.compile_options = !{!19, !20, !21}
!llvm.ident = !{!22}
!air.version = !{!23}
!air.language_version = !{!24}
!air.source_file_name = !{!25}

!0 = !{i32 2, !"SDK Version", [2 x i32] [i32 26, i32 0]}
!1 = !{i32 1, !"wchar_size", i32 4}
!2 = !{i32 7, !"frame-pointer", i32 2}
!3 = !{i32 7, !"air.max_device_buffers", i32 31}
!4 = !{i32 7, !"air.max_constant_buffers", i32 31}
!5 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!6 = !{i32 7, !"air.max_textures", i32 128}
!7 = !{i32 7, !"air.max_read_write_textures", i32 8}
!8 = !{i32 7, !"air.max_samplers", i32 16}
!9 = !{void (%struct.Args addrspace(1)*, <2 x i32>, i32)* @use_args, !10, !11}
!10 = !{}
!11 = !{!12, !17, !18}
!12 = !{i32 0, !"air.indirect_buffer", !"air.buffer_size", i32 24, !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.struct_type_info", !13, !"air.arg_type_size", i32 24, !"air.arg_type_align_size", i32 8, !"air.arg_type_name", !"Args", !"air.arg_name", !"args"}
!13 = !{i32 0, i32 8, i32 0, !"float", !"data", !"air.indirect_argument", !14, i32 8, i32 8, i32 0, !"float", !"scale", !"air.indirect_argument", !15, i32 16, i32 8, i32 0, !"texture2d<float, read>", !"tex", !"air.indirect_argument", !16}
!14 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"data"}
!15 = !{i32 1, !"air.buffer", !"air.buffer_size", i32 4, !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"scale"}
!16 = !{i32 2, !"air.texture", !"air.location_index", i32 2, i32 1, !"air.read", !"air.arg_type_name", !"texture2d<float, read>", !"air.arg_name", !"tex"}
!17 = !{i32 1, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint2", !"air.arg_name", !"gid"}
!18 = !{i32 2, !"air.thread_index_in_threadgroup", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!19 = !{!"air.compile.denorms_disable"}
!20 = !{!"air.compile.fast_math_enable"}
!21 = !{!"air.compile.framebuffer_fetch_enable"}
!22 = !{!"Apple metal version 32023.830 (metalfe-32023.830.2)"}
!23 = !{i32 2, i32 8, i32 0}
!24 = !{!"Metal", i32 4, i32 0, i32 0}
!25 = !{!"<runner-workspace>/examples/metal-wine-corpus/argbuf.metal"}
!26 = !{!27, !28, i64 0}
!27 = !{!"_ZTSN5metal9texture2dIfLNS_6accessE1ELNS_16memory_coherenceE0EvEE", !28, i64 0}
!28 = !{!"__metal_texture_2d_t", !29, i64 0}
!29 = !{!"omnipotent char", !30, i64 0}
!30 = !{!"Simple C++ TBAA"}
!31 = !{!32}
!32 = distinct !{!32, !33, !"air-alias-scope-arg(0)"}
!33 = distinct !{!33, !"air-alias-scopes(use_args)"}
!34 = !{!35, !36, i64 8}
!35 = !{!"_ZTS4Args", !36, i64 0, !36, i64 8, !27, i64 16}
!36 = !{!"any pointer", !29, i64 0}
!37 = !{!38, !38, i64 0}
!38 = !{!"float", !29, i64 0}
!39 = !{!35, !36, i64 0}
