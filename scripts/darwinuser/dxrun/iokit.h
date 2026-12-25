/* dxrun: the IOKit and IOSurface stand-ins (10.INIX-663), and the parts of mach.c they use. */
#ifndef DX_IOKIT_H
#define DX_IOKIT_H
#include "dx.h"
/* mach.c */
u32 dx_kobject_port(int obj);                   /* a new IOKit kernel-object port for objs[obj] (one send right) */
void dx_reply_simple(u32 reply, u32 id, u32 *body, u32 words);
void dx_reply_rc(u32 reply, u32 id, int rc);
void dx_reply_port1(u32 reply, u32 id, u32 name, u32 disp, u32 *extra, u32 nextra);
void dx_reply_raw(u32 reply, u32 id, u32 *msg, u32 size);
/* iokit.c */
u32 dx_iokit_main_port(void);
const char *dx_platform_uuid(void);              /* 10.INIX-758: IOPlatformUUID and gethostuuid */
int dx_iokit_server(int obj, u32 *req, u32 size, u32 reply);
/* iosurface.c */
const char *dx_iosurface_class(void);
int dx_iosurface_method(u32 id, u32 *req, u32 size, u32 reply);
#endif
