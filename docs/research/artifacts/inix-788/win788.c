/* N threads start together; each sleeps 10 ms twice; print each thread's start offset and its 2-sleep window (ms). */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/event.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
static int mode; /* 0 nanosleep, 1 kevent timeout, 2 kqueue + loopback listen/connect then kevent */
static double T0;
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1e3+t.tv_nsec/1e6;}
struct r{double start,setup,s1,s2;};
static struct r *res;
static void sl(int kq){
  if(mode==0){struct timespec ts={0,10000000};nanosleep(&ts,0);return;}
  struct kevent ev; struct timespec ts={0,10000000}; kevent(kq,0,0,&ev,1,&ts);
}
static void *th(void *a){
  long i=(long)a; double s=now(); int kq=-1;
  if(mode>=1) kq=kqueue();
  if(mode==2){int l=socket(AF_INET,SOCK_STREAM,0);struct sockaddr_in sa;memset(&sa,0,sizeof sa);sa.sin_len=sizeof sa;sa.sin_family=AF_INET;sa.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    bind(l,(void*)&sa,sizeof sa);listen(l,8);socklen_t n=sizeof sa;getsockname(l,(void*)&sa,&n);int c=socket(AF_INET,SOCK_STREAM,0);connect(c,(void*)&sa,sizeof sa);
    struct kevent ev;EV_SET(&ev,l,EVFILT_READ,EV_ADD,0,0,0);kevent(kq,&ev,1,0,0,0);}
  double b=now(); sl(kq); double c=now(); sl(kq); double d=now();
  res[i].start=s-T0; res[i].setup=b-s; res[i].s1=c-b; res[i].s2=d-c; return 0;
}
int main(int argc,char**argv){
  int n=atoi(argv[1]); mode=argc>2?atoi(argv[2]):0; res=calloc(n,sizeof *res); pthread_t *t=calloc(n,sizeof *t);
  T0=now(); for(long i=0;i<n;i++) pthread_create(&t[i],0,th,(void*)i);
  for(int i=0;i<n;i++) pthread_join(t[i],0);
  double mx=0,mxs=0; for(int i=0;i<n;i++){double w=res[i].s1+res[i].s2; if(w>mx)mx=w; if(res[i].start>mxs)mxs=res[i].start;
    printf("t%02d start %7.2f setup %7.2f s1 %6.2f s2 %6.2f win %6.2f\n",i,res[i].start,res[i].setup,res[i].s1,res[i].s2,w);}
  printf("N=%d mode=%d maxwin %.2f maxstart %.2f total %.2f\n",n,mode,mx,mxs,now()-T0); return 0;
}
