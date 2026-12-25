#pragma once
// With -cxx-interoperability-mode the importing Swift module parses this header as C++, so C declarations need linkage guards.
#ifdef __cplusplus
extern "C" {
#endif
int ccore_add(int a, int b);
#ifdef __cplusplus
}
#endif
