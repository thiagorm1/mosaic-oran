#include "rc_codec.h"
#include "sm/rc_sm/enc/rc_enc_asn.h"
#include "sm/rc_sm/dec/rc_dec_asn.h"
#include "sm/rc_sm/ie/ir/ran_parameter_value.h"
#include <string.h>

rc_ctrl_req_data_t orange_encode_control(const orange_cmf_wire* command) {
    rc_ctrl_req_data_t request = {0};
    request.hdr.format = FORMAT_1_E2SM_RC_CTRL_HDR;
    request.hdr.frmt_1.ric_style_type = ORANGE_CMF_STYLE;
    request.hdr.frmt_1.ctrl_act_id = ORANGE_CMF_ACTION;
    request.hdr.frmt_1.ue_id.type = GNB_UE_ID_E2SM;
    request.hdr.frmt_1.ue_id.gnb.amf_ue_ngap_id = 1;
    request.hdr.frmt_1.ue_id.gnb.guami.plmn_id.mcc = 1;
    request.hdr.frmt_1.ue_id.gnb.guami.plmn_id.mnc = 1;
    request.hdr.frmt_1.ue_id.gnb.guami.plmn_id.mnc_digit_len = 2;
    request.msg.format = FORMAT_1_E2SM_RC_CTRL_MSG;
    request.msg.frmt_1.sz_ran_param = 7;
    request.msg.frmt_1.ran_param = calloc(7, sizeof(seq_ran_param_t));
    const int64_t values[] = {ORANGE_CMF_MAGIC, command->source, command->cell,
                              command->parameter, command->value, command->time_us, command->lease_us};
    for (size_t i=0; i<7; ++i) {
        seq_ran_param_t* parameter = &request.msg.frmt_1.ran_param[i];
        parameter->ran_param_id = 100+i;
        parameter->ran_param_val.type = ELEMENT_KEY_FLAG_FALSE_RAN_PARAMETER_VAL_TYPE;
        parameter->ran_param_val.flag_false = calloc(1, sizeof(ran_parameter_value_t));
        parameter->ran_param_val.flag_false->type = INTEGER_RAN_PARAMETER_VALUE;
        parameter->ran_param_val.flag_false->int_ran = values[i];
    }
    return request;
}

int orange_decode_control(size_t hlen, const uint8_t* header, size_t mlen,
                          const uint8_t* message, orange_cmf_wire* command) {
    e2sm_rc_ctrl_hdr_t hdr = rc_dec_ctrl_hdr_asn(hlen, header);
    int ours = hdr.format == FORMAT_1_E2SM_RC_CTRL_HDR && hdr.frmt_1.ric_style_type == ORANGE_CMF_STYLE;
    int valid_action = ours && hdr.frmt_1.ctrl_act_id == ORANGE_CMF_ACTION;
    free_e2sm_rc_ctrl_hdr(&hdr);
    if (!ours) return 0;
    if (!valid_action) return -1;
    e2sm_rc_ctrl_msg_t msg = rc_dec_ctrl_msg_asn(mlen, message);
    int64_t values[7] = {0};
    unsigned mask = 0;
    int valid = msg.format == FORMAT_1_E2SM_RC_CTRL_MSG && msg.frmt_1.sz_ran_param == 7;
    if (valid) for (size_t i=0; i<msg.frmt_1.sz_ran_param; ++i) {
        const seq_ran_param_t* p = &msg.frmt_1.ran_param[i];
        if (p->ran_param_id<100 || p->ran_param_id>106 ||
            p->ran_param_val.type != ELEMENT_KEY_FLAG_FALSE_RAN_PARAMETER_VAL_TYPE ||
            !p->ran_param_val.flag_false || p->ran_param_val.flag_false->type != INTEGER_RAN_PARAMETER_VALUE) {
            valid = 0; break;
        }
        unsigned index = p->ran_param_id - 100;
        if (mask & (1u<<index)) { valid=0; break; }
        mask |= 1u<<index;
        values[index] = p->ran_param_val.flag_false->int_ran;
    }
    free_e2sm_rc_ctrl_msg(&msg);
    if (!valid || mask != 127 || values[0] != ORANGE_CMF_MAGIC ||
        (values[1]!=1 && values[1]!=2) || values[2]<0 || values[2]>ORANGE_CMF_MAX_CELLS ||
        values[3]<0 || values[3]>3 || values[5]<0 || values[6]<=0) return -1;
    if ((values[3]>0 && values[2]==0) || (values[3]==1 && (values[4]<=0 || values[4]>2560000)) ||
        ((values[3]==2 || values[3]==3) && (values[4]<0 || values[4]>15000))) return -1;
    *command = (orange_cmf_wire){values[1],values[2],values[3],values[4],values[5],values[6]};
    return 1;
}

int orange_cmf_filter(unsigned xapp_id, const char* node, size_t hlen, const uint8_t* header,
                      size_t mlen, const uint8_t* message) {
    orange_cmf_wire command;
    int kind = orange_decode_control(hlen, header, mlen, message, &command);
    if (kind==0) return 1;
    if (kind<0) return 0;
    return orange_cmf_decide(node, xapp_id, &command);
}
