/* dxrun: the IOSurfaceRoot user client (10.INIX-663). */
#include "dx.h"
#include "iokit.h"

const char *dx_iosurface_class(void) { return "IOSurfaceRootUserClient"; }

int dx_iosurface_method(u32 id, u32 *req, u32 size, u32 reply)
{
    DX_TRACE(1, "dxrun: iosurface method id %u size %u:", id, size);
    for (u32 i = 0; i < size / 4 && i < 96; i++) DX_TRACE(1, " %08x", req[i]);
    DX_TRACE(1, "\n");
    dx_reply_rc(reply, id, (int)0xe00002c7);
    return 0;
}
