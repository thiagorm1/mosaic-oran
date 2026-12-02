#include "control_sync.h"
#include <errno.h>
#include <pthread.h>
#include <time.h>
#include <stdio.h>
#include <stdlib.h>

static pthread_mutex_t mutex=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed=PTHREAD_COND_INITIALIZER;
static uint16_t pending;
static int armed,done,result;

int orange_cmf_arm(uint16_t request_id) {
    pthread_mutex_lock(&mutex);
    if (armed) {pthread_mutex_unlock(&mutex);return 0;}
    pending=request_id;armed=1;done=0;result=-1;
    if (getenv("ORANGE_CMF_TRACE")) fprintf(stderr,"[CMF-sync] arm %u\n",request_id);
    pthread_mutex_unlock(&mutex);return 1;
}
int orange_cmf_reply(uint16_t request_id,int accepted) {
    pthread_mutex_lock(&mutex);
    int ours=armed && request_id==pending;
    if (getenv("ORANGE_CMF_TRACE")) fprintf(stderr,"[CMF-sync] reply %u pending=%u armed=%d accepted=%d ours=%d\n",request_id,pending,armed,accepted,ours);
    if (ours) {done=1;result=accepted;pthread_cond_signal(&changed);}
    pthread_mutex_unlock(&mutex);return ours;
}
int orange_cmf_wait(uint16_t request_id,unsigned timeout_ms) {
    struct timespec deadline;clock_gettime(CLOCK_REALTIME,&deadline);
    deadline.tv_sec+=timeout_ms/1000;
    deadline.tv_nsec+=(timeout_ms%1000)*1000000L;
    if (deadline.tv_nsec>=1000000000L) {++deadline.tv_sec;deadline.tv_nsec-=1000000000L;}
    pthread_mutex_lock(&mutex);
    int rc=0;
    while (armed && pending==request_id && !done && !rc)
        rc=pthread_cond_timedwait(&changed,&mutex,&deadline);
    int answer=!rc && armed && pending==request_id && done?result:-1;
    if (answer<0) fprintf(stderr,"[CMF-sync] timeout request=%u pending=%u rc=%d done=%d\n",request_id,pending,rc,done);
    armed=0;done=0;
    pthread_mutex_unlock(&mutex);return answer;
}
