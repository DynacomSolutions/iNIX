/* Freestanding aarch64 Linux control: N clone threads, each sleeps 10 ms, runs its 1/N slice (mode 6) or all (mode 3) of the fresh
 * functions, sleeps 10 ms. No dxrun, no libc. Prints the max window and the max middle part in microseconds. */
typedef unsigned long u64; typedef unsigned long uint64_t;
typedef uint64_t (*gf)(uint64_t); extern const gf gtab[]; extern const int gcount;
static long sys6(long n,long a,long b,long c,long d,long e,long f){register long x8 __asm__("x8")=n;register long x0 __asm__("x0")=a;register long x1 __asm__("x1")=b;register long x2 __asm__("x2")=c;register long x3 __asm__("x3")=d;register long x4 __asm__("x4")=e;register long x5 __asm__("x5")=f;__asm__ volatile("svc #0":"+r"(x0):"r"(x8),"r"(x1),"r"(x2),"r"(x3),"r"(x4),"r"(x5):"memory","cc");return x0;}
struct ts{long s,ns;};
static u64 now(void){struct ts t;sys6(113,1,(long)&t,0,0,0,0);return t.s*1000000ul+t.ns/1000;}
static int N,mode; static u64 T0; static volatile uint64_t sink;
static u64 win[64],mid[64]; static volatile int ctid[64];
static void slp(void){struct ts t={0,10000000};sys6(101,(long)&t,0,0,0,0,0);}
static void run(int a,int b){uint64_t x=1;for(int i=a;i<b;i++)x=gtab[i](x);sink+=x;}
static void th(long i){u64 s=now();slp();u64 b=now();if(mode==6){int p=gcount/N;run(i*p,(i+1)*p);}else run(0,gcount);u64 c=now();slp();u64 d=now();win[i]=d-s;mid[i]=c-b;}
__attribute__((noreturn,used)) void child(long i){th(i);sys6(93,0,0,0,0,0,0);for(;;);}
static long spawn(long i,char*stk,volatile int*ct){
  register long x8 __asm__("x8")=220; register long x0 __asm__("x0")=0x100|0x200|0x400|0x800|0x10000|0x40000|0x200000|0x1000000;
  register long x1 __asm__("x1")=(long)stk; register long x2 __asm__("x2")=0; register long x3 __asm__("x3")=0; register long x4 __asm__("x4")=(long)ct;
  register long x9 __asm__("x9")=i;
  __asm__ volatile("svc #0\n cbnz x0, 1f\n mov x0, x9\n bl child\n1:":"+r"(x0):"r"(x8),"r"(x1),"r"(x2),"r"(x3),"r"(x4),"r"(x9):"memory","cc","x30");
  return x0;}
static char stacks[64][65536] __attribute__((aligned(16)));
static void put(const char*s){int n=0;while(s[n])n++;sys6(64,1,(long)s,n,0,0,0);}
static void putn(u64 v){char b[24];int i=23;b[i]=0;do{b[--i]='0'+v%10;v/=10;}while(v);put(b+i);}
static int atoi_(const char*s){int v=0;while(*s>='0'&&*s<='9')v=v*10+*s++-'0';return v;}
void cmain(long*sp){int argc=(int)sp[0];char**argv=(char**)(sp+1);N=atoi_(argv[1]);mode=argc>2?atoi_(argv[2]):6;
  T0=now(); for(long i=0;i<N;i++){ctid[i]=1; spawn(i,stacks[i]+65536,&ctid[i]);}
  for(int i=0;i<N;i++) while(ctid[i]) sys6(98,(long)&ctid[i],0,1,0,0,0);
  u64 mw=0,mm=0;for(int i=0;i<N;i++){if(win[i]>mw)mw=win[i];if(mid[i]>mm)mm=mid[i];}
  put("linux N=");putn(N);put(" mode=");putn(mode);put(" maxwin_us ");putn(mw);put(" maxmid_us ");putn(mm);put(" total_us ");putn(now()-T0);put("\n");sys6(94,0,0,0,0,0,0);}
__asm__(".globl _start\n_start:\n mov x0, sp\n bl cmain\n");
