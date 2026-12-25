#include "BinKit.h"
#ifndef BINKIT_SLICE
#error "define BINKIT_SLICE"
#endif
const char *binkit_slice(void) { return "binkit-slice:" BINKIT_SLICE; }
