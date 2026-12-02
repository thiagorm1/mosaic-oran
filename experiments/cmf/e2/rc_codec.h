#pragma once
#include "wire.h"
#include "sm/rc_sm/ie/rc_data_ie.h"
rc_ctrl_req_data_t orange_encode_control(const orange_cmf_wire* command);
// 0 = other RC profile, 1 = valid experimental CMF command, -1 = invalid CMF command.
int orange_decode_control(size_t hlen, const uint8_t* header, size_t mlen,
                          const uint8_t* message, orange_cmf_wire* command);
