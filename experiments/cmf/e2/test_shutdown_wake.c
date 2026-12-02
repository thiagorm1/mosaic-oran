#include "shutdown_wake.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <unistd.h>

typedef struct {asio_xapp_t io;int received;} test_state;
static void* receive(void* p) {
    test_state* state=p;state->received=event_asio_xapp(&state->io);return NULL;
}
int main(void) {
    // Exercise the real FlexRIC epoll receiver and CMF shutdown wake helper.
    for (int early=0;early<2;++early) {
        test_state state={0};init_asio_xapp(&state.io);pthread_t thread;
        int fd=-1;
        if (early) fd=orange_cmf_wake_io(&state.io);
        assert(pthread_create(&thread,NULL,receive,&state)==0);
        if (!early) {usleep(10000);fd=orange_cmf_wake_io(&state.io);}
        assert(pthread_join(thread,NULL)==0);
        assert(state.received==fd);
        rm_fd_asio_xapp(&state.io,fd);close(state.io.efd);
    }
    puts("xApp shutdown: queued and in-flight epoll wakes passed");return 0;
}
