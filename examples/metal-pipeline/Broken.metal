// 4.INIX-169 negative: a syntax error that Apple's front end must report.
#include <metal_stdlib>
kernel void broken(device float *o [[buffer(0)]], uint i [[thread_position_in_grid]]) {
    o[i] = ;
}
