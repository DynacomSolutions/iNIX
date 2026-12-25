#ifndef DX_MKTIMER_H
#define DX_MKTIMER_H

void dx_mktimer_cadence(const char *dir, const char *start);

/* 10.INIX-949: single reusable worker thread for mk_timer ports (mach.c). */
int dx_mktimer_arm_locked(u32 port, u64 deadline, int gen);
void dx_mktimer_kick(int wake);
void dx_mktimer_cancel(u32 port);
void dx_mktimer_atfork(int take);
void dx_mktimer_forked(void);

/* Called outside mkt_lock when a timer expires; implemented in mach.c (or the host test). */
void dx_mktimer_fire(u32 port, u64 deadline, int gen);

#endif
