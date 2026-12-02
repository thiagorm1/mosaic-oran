/* Exercise the actual iApp receive-loop event registration with queued records. */
#include "asio_iapp.h"
#include <assert.h>
#include <stdio.h>
#include <sys/socket.h>
#include <unistd.h>

int main(void) {
    int sockets[2];
    assert(socketpair(AF_UNIX,SOCK_DGRAM,0,sockets)==0);
    asio_iapp_t io;
    init_asio_iapp(&io);
    add_fd_asio_iapp(&io,sockets[1]);
    // Both records are queued before the first wake-up. The production loop
    // receives one record per event; the second must remain visible to epoll.
    assert(send(sockets[0],"a",1,0)==1);
    assert(send(sockets[0],"b",1,0)==1);
    char value;
    assert(event_asio_iapp(&io)==sockets[1]);
    assert(recv(sockets[1],&value,1,0)==1 && value=='a');
    assert(event_asio_iapp(&io)==sockets[1]);
    assert(recv(sockets[1],&value,1,0)==1 && value=='b');
    rm_fd_asio_iapp(&io,sockets[1]);
    close(sockets[0]);close(io.efd);
    puts("iApp: both queued records remain readable across separate event-loop iterations");
    return 0;
}
