#pragma once
#include <stdint.h>
int orange_cmf_arm(uint16_t request_id);
int orange_cmf_reply(uint16_t request_id,int accepted);
int orange_cmf_wait(uint16_t request_id,unsigned timeout_ms);
