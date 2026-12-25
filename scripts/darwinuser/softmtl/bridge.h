/* 10.INIX-710: softmtl's GPU bridge client (bridge.c). */
#ifndef SOFTMTL_BRIDGE_H
#define SOFTMTL_BRIDGE_H
#include <stddef.h>
#include <stdint.h>
#include "mtlwire.h"

enum { SMB_LIB, SMB_FN, SMB_CPIPE, SMB_RPIPE, SMB_BUF, SMB_TEX, SMB_SAMP };   /* id counters */

int smb_on(void);                                   /* INIX_SOFTMTL_GPU is set and mtlhost answered */
int smb_configured(void);                           /* remains true after transport loss */
const char *smb_device(void);                       /* the host's Vulkan device name */
uint32_t smb_id(int kind);                          /* a new id of one kind, from 1 */
/* one request and its reply; returns the reply status (0 ok). *rep (malloc'ed, NUL-terminated) gets the payload: data, or the error text. */
int smb_call(uint32_t op, const void *p, size_t n, void **rep, size_t *rn);
int smb_call2(uint32_t op, const void *p, size_t n, const void *p2, size_t n2, void **rep, size_t *rn);
/* Return a function reply with mw_argbuf_v2 records, including after legacy fallback. */
int smb_fn(const void *p, size_t n, void **rep, size_t *rn);
int smb_rpipe(const void *p, size_t n, const struct mw_blend secondary[MW_SECONDARY_COLORS], void **rep, size_t *rn);
void smb_free(uint32_t kind, uint32_t id);          /* kind 0 buffer 1 texture 2 sampler; sent with the next request */
#endif
