/* modes: 3 = fresh code (never run) between the sleeps; 4 = the same code, run once by main first (warm);
 * 5 = 300 warm Darwin calls (getppid) between the sleeps; 6 = each thread runs its own disjoint slice of fresh code */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>
typedef uint64_t (*gf)(uint64_t); extern const gf gtab[]; extern const int gcount;
static int mode, N; static double T0;
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1e3+t.tv_nsec/1e6;}
struct r{double start,s1,mid,s2;}; static struct r *res; static volatile uint64_t sink;
static void slp(void){struct timespec ts={0,10000000};nanosleep(&ts,0);}
static void run(int a,int b){uint64_t x=1; for(int i=a;i<b;i++) x=gtab[i](x); sink+=x;}
static void midwork(long i){
  if(mode==3||mode==4) run(0,gcount);
  else if(mode==5) for(int k=0;k<300;k++) sink+=getppid();
  else if(mode==6){int per=gcount/N; run(i*per,(i+1)*per);}
}
static void *th(void *a){ long i=(long)a; double s=now(); slp(); double b=now(); midwork(i); double c=now(); slp(); double d=now();
  res[i].start=s-T0; res[i].s1=b-s; res[i].mid=c-b; res[i].s2=d-c; return 0; }
int main(int argc,char**argv){
  N=atoi(argv[1]); mode=atoi(argv[2]); res=calloc(N,sizeof *res); pthread_t *t=calloc(N,sizeof *t);
  if(mode==4) run(0,gcount);
  if(mode==5) for(int k=0;k<300;k++) sink+=getppid();
  double c0=now(); T0=c0; for(long i=0;i<N;i++) pthread_create(&t[i],0,th,(void*)i); double c1=now();
  for(int i=0;i<N;i++) pthread_join(t[i],0);
  double mx=0,mm=0; for(int i=0;i<N;i++){double w=res[i].s1+res[i].mid+res[i].s2; if(w>mx)mx=w; if(res[i].mid>mm)mm=res[i].mid;
    if(getenv("V")) printf("t%02d start %7.2f s1 %6.2f mid %6.2f s2 %6.2f win %6.2f\n",i,res[i].start,res[i].s1,res[i].mid,res[i].s2,w);}
  printf("N=%2d mode=%d maxwin %6.2f maxmid %6.2f create %.2f ms/thread\n",N,mode,mx,mm,(c1-c0)/N); return 0;
}
