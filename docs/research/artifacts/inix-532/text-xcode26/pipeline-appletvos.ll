; ModuleID = 'pipeline-appletvos.ll'
source_filename = "<runner-workspace>/examples/metal-pipeline/Shaders.metal"
target datalayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
target triple = "air64_v28-apple-tvos26.0.0"

%struct._texture_2d_t = type opaque
%struct._sampler_t = type opaque

; Function Attrs: argmemonly mustprogress nofree norecurse nosync nounwind willreturn
define void @scale_add(float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %0, float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %1, float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %2, float addrspace(2)* nocapture noundef readonly align 4 dereferenceable(4) "air-buffer-no-alias" %3, i32 noundef %4) local_unnamed_addr #0 {
  %6 = zext i32 %4 to i64
  %7 = getelementptr inbounds float, float addrspace(1)* %0, i64 %6
  %8 = load float, float addrspace(1)* %7, align 4, !tbaa !38, !alias.scope !42, !noalias !45
  %9 = load float, float addrspace(2)* %3, align 4, !tbaa !38, !alias.scope !49, !noalias !50
  %10 = fmul fast float %9, %8
  %11 = getelementptr inbounds float, float addrspace(1)* %1, i64 %6
  %12 = load float, float addrspace(1)* %11, align 4, !tbaa !38, !alias.scope !51, !noalias !52
  %13 = fadd fast float %10, %12
  %14 = getelementptr inbounds float, float addrspace(1)* %2, i64 %6
  store float %13, float addrspace(1)* %14, align 4, !tbaa !38, !alias.scope !53, !noalias !54
  ret void
}

; Function Attrs: mustprogress nofree nosync nounwind readnone willreturn
define <{ <4 x float>, <2 x float> }> @tri_vertex(i32 noundef %0) local_unnamed_addr #1 {
  %2 = alloca [3 x <2 x float>], align 8
  %3 = bitcast [3 x <2 x float>]* %2 to i8*
  call void @llvm.lifetime.start.p0i8(i64 24, i8* nonnull %3) #5
  %4 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 0
  store <2 x float> <float -1.000000e+00, float -1.000000e+00>, <2 x float>* %4, align 8
  %5 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 1
  store <2 x float> <float 3.000000e+00, float -1.000000e+00>, <2 x float>* %5, align 8
  %6 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 2
  store <2 x float> <float -1.000000e+00, float 3.000000e+00>, <2 x float>* %6, align 8
  %7 = zext i32 %0 to i64
  %8 = getelementptr inbounds [3 x <2 x float>], [3 x <2 x float>]* %2, i64 0, i64 %7
  %9 = load <2 x float>, <2 x float>* %8, align 8, !tbaa !55
  %10 = shufflevector <2 x float> %9, <2 x float> poison, <4 x i32> <i32 0, i32 1, i32 undef, i32 undef>
  %11 = shufflevector <4 x float> %10, <4 x float> <float poison, float poison, float 0.000000e+00, float 1.000000e+00>, <4 x i32> <i32 0, i32 1, i32 6, i32 7>
  %12 = fmul fast <2 x float> %9, <float 5.000000e-01, float 5.000000e-01>
  %13 = fadd fast <2 x float> %12, <float 5.000000e-01, float 5.000000e-01>
  call void @llvm.lifetime.end.p0i8(i64 24, i8* nonnull %3) #5
  %14 = insertvalue <{ <4 x float>, <2 x float> }> undef, <4 x float> %11, 0
  %15 = insertvalue <{ <4 x float>, <2 x float> }> %14, <2 x float> %13, 1
  ret <{ <4 x float>, <2 x float> }> %15
}

; Function Attrs: argmemonly nocallback nofree nosync nounwind willreturn
declare void @llvm.lifetime.start.p0i8(i64 immarg, i8* nocapture) #2

; Function Attrs: argmemonly nocallback nofree nosync nounwind willreturn
declare void @llvm.lifetime.end.p0i8(i64 immarg, i8* nocapture) #2

; Function Attrs: argmemonly convergent mustprogress nofree nounwind readonly willreturn
define <4 x float> @tri_fragment(<4 x float> %0, <2 x float> %1, %struct._texture_2d_t addrspace(1)* nocapture readonly %2, %struct._sampler_t addrspace(2)* nocapture readonly %3) local_unnamed_addr #3 {
  %5 = tail call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(%struct._texture_2d_t addrspace(1)* nocapture readonly %2, %struct._sampler_t addrspace(2)* nocapture readonly %3, <2 x float> %1, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0) #6, !alias.scope !56
  %6 = extractvalue { <4 x float>, i8 } %5, 0
  ret <4 x float> %6
}

; Function Attrs: argmemonly convergent mustprogress nofree nounwind readonly willreturn
declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(%struct._texture_2d_t addrspace(1)* nocapture readonly, %struct._sampler_t addrspace(2)* nocapture readonly, <2 x float>, i1, <2 x i32>, i1, float, float, i32) local_unnamed_addr #4

attributes #0 = { argmemonly mustprogress nofree norecurse nosync nounwind willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #1 = { mustprogress nofree nosync nounwind readnone willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="0" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #2 = { argmemonly nocallback nofree nosync nounwind willreturn }
attributes #3 = { argmemonly convergent mustprogress nofree nounwind readonly willreturn "approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="128" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true" }
attributes #4 = { argmemonly convergent mustprogress nofree nounwind readonly willreturn }
attributes #5 = { nounwind }
attributes #6 = { argmemonly convergent nounwind readonly willreturn }

!llvm.module.flags = !{!0, !1, !2, !3, !4, !5, !6, !7, !8}
!air.kernel = !{!9}
!air.vertex = !{!17}
!air.fragment = !{!23}
!air.compile_options = !{!31, !32, !33}
!llvm.ident = !{!34}
!air.version = !{!35}
!air.language_version = !{!36}
!air.source_file_name = !{!37}

!0 = !{i32 2, !"SDK Version", [2 x i32] [i32 26, i32 0]}
!1 = !{i32 1, !"wchar_size", i32 4}
!2 = !{i32 7, !"frame-pointer", i32 2}
!3 = !{i32 7, !"air.max_device_buffers", i32 31}
!4 = !{i32 7, !"air.max_constant_buffers", i32 31}
!5 = !{i32 7, !"air.max_threadgroup_buffers", i32 31}
!6 = !{i32 7, !"air.max_textures", i32 128}
!7 = !{i32 7, !"air.max_read_write_textures", i32 8}
!8 = !{i32 7, !"air.max_samplers", i32 16}
!9 = !{void (float addrspace(1)*, float addrspace(1)*, float addrspace(1)*, float addrspace(2)*, i32)* @scale_add, !10, !11}
!10 = !{}
!11 = !{!12, !13, !14, !15, !16}
!12 = !{i32 0, !"air.buffer", !"air.location_index", i32 0, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"a"}
!13 = !{i32 1, !"air.buffer", !"air.location_index", i32 1, i32 1, !"air.read", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"b"}
!14 = !{i32 2, !"air.buffer", !"air.location_index", i32 2, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"out"}
!15 = !{i32 3, !"air.buffer", !"air.buffer_size", i32 4, !"air.location_index", i32 3, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"k"}
!16 = !{i32 4, !"air.thread_position_in_grid", !"air.arg_type_name", !"uint", !"air.arg_name", !"i"}
!17 = !{<{ <4 x float>, <2 x float> }> (i32)* @tri_vertex, !18, !21}
!18 = !{!19, !20}
!19 = !{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"position"}
!20 = !{!"air.vertex_output", !"generated(2uvDv2_f)", !"air.arg_type_name", !"float2", !"air.arg_name", !"uv"}
!21 = !{!22}
!22 = !{i32 0, !"air.vertex_id", !"air.arg_type_name", !"uint", !"air.arg_name", !"vid"}
!23 = !{<4 x float> (<4 x float>, <2 x float>, %struct._texture_2d_t addrspace(1)*, %struct._sampler_t addrspace(2)*)* @tri_fragment, !24, !26}
!24 = !{!25}
!25 = !{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}
!26 = !{!27, !28, !29, !30}
!27 = !{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4", !"air.arg_name", !"position", !"air.arg_unused"}
!28 = !{i32 1, !"air.fragment_input", !"generated(2uvDv2_f)", !"air.center", !"air.perspective", !"air.arg_type_name", !"float2", !"air.arg_name", !"uv"}
!29 = !{i32 2, !"air.texture", !"air.location_index", i32 0, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float, sample>", !"air.arg_name", !"tex"}
!30 = !{i32 3, !"air.sampler", !"air.location_index", i32 0, i32 1, !"air.arg_type_name", !"sampler", !"air.arg_name", !"s"}
!31 = !{!"air.compile.denorms_disable"}
!32 = !{!"air.compile.fast_math_enable"}
!33 = !{!"air.compile.framebuffer_fetch_enable"}
!34 = !{!"Apple metal version 32023.830 (metalfe-32023.830.2)"}
!35 = !{i32 2, i32 8, i32 0}
!36 = !{!"Metal", i32 4, i32 0, i32 0}
!37 = !{!"<runner-workspace>/examples/metal-pipeline/Shaders.metal"}
!38 = !{!39, !39, i64 0}
!39 = !{!"float", !40, i64 0}
!40 = !{!"omnipotent char", !41, i64 0}
!41 = !{!"Simple C++ TBAA"}
!42 = !{!43}
!43 = distinct !{!43, !44, !"air-alias-scope-arg(0)"}
!44 = distinct !{!44, !"air-alias-scopes(scale_add)"}
!45 = !{!46, !47, !48}
!46 = distinct !{!46, !44, !"air-alias-scope-arg(1)"}
!47 = distinct !{!47, !44, !"air-alias-scope-arg(2)"}
!48 = distinct !{!48, !44, !"air-alias-scope-arg(3)"}
!49 = !{!48}
!50 = !{!43, !46, !47}
!51 = !{!46}
!52 = !{!43, !47, !48}
!53 = !{!47}
!54 = !{!43, !46, !48}
!55 = !{!40, !40, i64 0}
!56 = !{!57, !59}
!57 = distinct !{!57, !58, !"air-alias-scope-textures"}
!58 = distinct !{!58, !"air-alias-scopes(tri_fragment)"}
!59 = distinct !{!59, !58, !"air-alias-scope-samplers"}
