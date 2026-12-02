#pragma once
#include <stddef.h>
#include <stdint.h>

// Experimental RC control profile: standard E2AP/E2SM-RC encoding, local semantics.
// This style/parameter set is not a standardized O-RAN mobility control profile.
enum { ORANGE_CMF_STYLE = 255, ORANGE_CMF_ACTION = 1, ORANGE_CMF_MAGIC = 20231110,
       ORANGE_CMF_MAX_CELLS = 61 };
typedef struct {
    int64_t source;       // 1 MRO, 2 MLB
    int64_t cell;         // 1-based cell within the E2 node
    int64_t parameter;    // 0 batch-end, 1 TTT, 2 hysteresis, 3 CIO
    int64_t value;        // TTT microseconds, hysteresis/CIO milli-dB
    int64_t time_us;      // simulation time, independent of wall-clock latency
    int64_t lease_us;
} orange_cmf_wire;

#ifdef __cplusplus
extern "C" {
#endif
double orange_mro_ttt(double ratio);
double orange_mro_hysteresis(double ratio);
double orange_mlb_cio(double load);
int orange_cmf_decide(const char* node, unsigned xapp_id, const orange_cmf_wire* command);
int orange_cmf_filter(unsigned xapp_id, const char* node,
                      size_t header_len, const uint8_t* header,
                      size_t message_len, const uint8_t* message);
#ifdef __cplusplus
}
#endif
