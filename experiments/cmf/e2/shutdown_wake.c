#include "shutdown_wake.h"
#include <stdio.h>
#include <stdlib.h>
#include <sys/eventfd.h>

int orange_cmf_wake_io(asio_xapp_t* io) {
    // A level-triggered eventfd retains the wake even if epoll_wait has not begun.
    int fd=eventfd(1,EFD_NONBLOCK|EFD_CLOEXEC);
    if (fd<0) {perror("CMF shutdown eventfd");abort();}
    add_fd_asio_xapp(io,fd);
    return fd;
}
