#import <Foundation/Foundation.h>
#include <stdio.h>
int main(int argc,char**argv){ int mode=argc>1?atoi(argv[1]):0;
  __block int n=0;
  if(mode==0){ dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200*NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ fprintf(stderr,"after fired\n"); exit(0);}); }
  if(mode==1){ dispatch_source_t t=dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,dispatch_get_main_queue()); dispatch_source_set_timer(t,dispatch_time(DISPATCH_TIME_NOW,0),16*NSEC_PER_MSEC,0); dispatch_source_set_event_handler(t,^{ if(++n==10){fprintf(stderr,"timer 10 ticks\n"); exit(0);} }); dispatch_resume(t); (void)CFBridgingRetain(t);}
  if(mode==2){ [NSTimer scheduledTimerWithTimeInterval:0.016 repeats:YES block:^(NSTimer*x){ if(++n==10){fprintf(stderr,"nstimer 10 ticks\n"); exit(0);} }]; }
  if(mode==3){ dispatch_async(dispatch_get_global_queue(0,0),^{ dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200*NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ fprintf(stderr,"bg after fired\n"); exit(0);}); }); }
  if(mode==4){ dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200*NSEC_PER_MSEC), dispatch_get_global_queue(0,0), ^{ fprintf(stderr,"global after fired\n"); exit(0);}); }
  if(mode==5){ dispatch_queue_t q=dispatch_queue_create("x",0); dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200*NSEC_PER_MSEC), q, ^{ fprintf(stderr,"serial after fired\n"); exit(0);}); }
  [[NSRunLoop mainRunLoop] run]; return 1; }
