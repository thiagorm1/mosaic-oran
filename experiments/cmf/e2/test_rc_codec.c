#include "rc_codec.h"
#include "control_sync.h"
#include "sm/rc_sm/enc/rc_enc_asn.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static int decode(rc_ctrl_req_data_t* request,orange_cmf_wire* output) {
    byte_array_t header=rc_enc_ctrl_hdr_asn(&request->hdr);
    byte_array_t message=rc_enc_ctrl_msg_asn(&request->msg);
    int result=orange_decode_control(header.len,header.buf,message.len,message.buf,output);
    free_byte_array(header);free_byte_array(message);return result;
}

int main(int argc,char** argv) {
    assert(argc==2);
    assert(orange_cmf_arm(41));
    assert(!orange_cmf_reply(42,1)); // An unrelated reply must not release this request.
    assert(orange_cmf_reply(41,1)); // Reply before entering wait is preserved.
    assert(orange_cmf_wait(41,100)==1);
    assert(orange_cmf_arm(42));
    assert(orange_cmf_reply(42,0));
    assert(orange_cmf_wait(42,100)==0); // Denial is distinct from transport failure.
    assert(orange_cmf_arm(43));
    assert(orange_cmf_wait(43,1)==-1);
    orange_cmf_wire input={1,1,1,128000,0,1100000},output={0};
    rc_ctrl_req_data_t request=orange_encode_control(&input);
    assert(decode(&request,&output)==1);
    assert(output.source==1 && output.cell==1 && output.parameter==1 && output.value==128000);
    assert(output.time_us==0 && output.lease_us==1100000);
    request.hdr.frmt_1.ric_style_type=1;
    assert(decode(&request,&output)==0); // Other RC profiles pass through the hook.
    request.hdr.frmt_1.ric_style_type=ORANGE_CMF_STYLE;
    request.msg.frmt_1.ran_param[0].ran_param_id=101;
    assert(decode(&request,&output)==-1); // Duplicate parameter IDs cannot shadow metadata.
    free_rc_ctrl_req_data(&request);
    input.lease_us=0;request=orange_encode_control(&input);
    assert(decode(&request,&output)==-1);
    free_rc_ctrl_req_data(&request);

    assert(setenv("ORANGE_CMF_MODE","prioritize_mro",1)==0);
    assert(setenv("ORANGE_CMF_AUDIT",argv[1],1)==0);
    input=(orange_cmf_wire){1,1,1,128000,0,1100000};
    assert(orange_cmf_decide("test-node",7,&input)==1);
    input=(orange_cmf_wire){2,1,3,2000,0,1100000};
    assert(orange_cmf_decide("test-node",8,&input)==0); // ICD blocked in the RIC.
    input.cell=2;
    assert(orange_cmf_decide("test-node",8,&input)==1);
    input.source=1;
    assert(orange_cmf_decide("test-node",8,&input)==0); // Same xApp identity cannot change role.
    puts("E2 RC codec round-trip, profile isolation, malformed metadata and RIC gate passed");
    return 0;
}
