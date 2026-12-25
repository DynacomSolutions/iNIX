/* 15.814: AArch64 LDRA[AB] (pointer-authenticated load) rewrite and fallback emulation.
 *
 * LDRAA / LDRAB encode a 10-bit signed scaled offset ([-4096, +4088], step 8) with optional
 * pre-index writeback (W=1). Standard unauthenticated 64-bit LDR/LDUR only cover:
 *   - wb=1: pre-index LDR Xt, [Xn, #simm9]!  (offset in [-256, +255])
 *   - wb=0, off >= 0: unsigned-offset LDR Xt, [Xn, #pimm]  (offset in [0, +32760])
 *   - wb=0, -256 <= off < 0: unscaled LDUR Xt, [Xn, #simm9]  (offset in [-256, -8])
 *
 * Out-of-range forms (wb=1 with off < -256 or off > 255, and wb=0 with off < -256) cannot be
 * rewritten in place into one instruction, and a code section may also hold inline data words
 * matching the LDRA bit pattern. Keeping those words unchanged matches mkroot.py unpac_section:
 * with PAC keys disabled (PR_PAC_SET_ENABLED_KEYS) the CPU runs them as plain loads. Otherwise
 * dx_emulate_ldra() handles an illegal instruction or a translation fault with PAC disabled in dxrun. */
#ifndef DX_LDRA_H
#define DX_LDRA_H

static inline int dx_is_ldra(u32 w)
{
    return (w & 0xff200400u) == 0xf8200400u;
}

static inline int dx_ldra_offset(u32 w)
{
    int imm = (int)((w >> 12) & 0x1ffu) | ((w & (1u << 22)) ? -512 : 0);
    return imm * 8;
}

static inline u32 dx_unpac_ldra(u32 w)
{
    int off = dx_ldra_offset(w);
    int wb = (int)((w >> 11) & 1u);
    u32 rr = w & 0x3ffu;
    if (wb && off >= -256 && off <= 255) return 0xf8400c00u | (((u32)off & 0x1ffu) << 12) | rr;
    if (!wb && off >= 0) return 0xf9400000u | ((u32)(off / 8) << 10) | rr;
    if (!wb && off >= -256) return 0xf8400000u | (((u32)off & 0x1ffu) << 12) | rr;
    return w;
}

/* Emulate an unauthenticated LDRA[AB] on a saved AArch64 register state.
 * Returns 1 on success (updates Rn if wb, Rt if Rt != 31, and *pc += 4),
 * 0 if w is not LDRA, or -1 if load64 fails (state left unchanged; writes
 * the computed target address to *fault_addr when non-NULL). */
static inline int dx_emulate_ldra(u32 w, u64 *regs, u64 *sp, u64 *pc,
                                  int (*load64)(u64 addr, u64 *out, void *ctx), void *ctx,
                                  u64 *fault_addr)
{
    if (!dx_is_ldra(w)) return 0;
    u32 rt = w & 31u;
    u32 rn = (w >> 5) & 31u;
    int wb = (int)((w >> 11) & 1u);
    i64 off = (i64)dx_ldra_offset(w);
    u64 base = rn == 31u ? *sp : regs[rn];
    u64 addr = base + (u64)off;
    u64 val = 0;
    if (!load64(addr, &val, ctx)) {
        if (fault_addr) *fault_addr = addr;
        return -1;
    }
    if (wb) {
        if (rn == 31u) *sp = addr;
        else regs[rn] = addr;
    }
    if (rt != 31u) regs[rt] = val;
    *pc += 4;
    return 1;
}

#endif
