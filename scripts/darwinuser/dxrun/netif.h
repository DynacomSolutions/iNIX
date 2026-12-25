/* 10.INIX-943: the synthetic interface state (netif.c) */
#ifndef DX_NETIF_H
#define DX_NETIF_H
#define DX_EN0_INDEX 6   /* the one interface that stands for the host's network: "en0", wired Ethernet, as on the Mac (10.INIX-947) */
u32 dx_if_route_reply(const u8 *m, u32 len, u8 *out, u32 cap);
u32 dx_if_list(u8 *out, u32 cap, u32 af, u32 ifindex);
long dx_if_ioctl(u64 req, u8 *ifr);
#endif
