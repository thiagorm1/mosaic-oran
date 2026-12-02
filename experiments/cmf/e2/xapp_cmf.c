#include "xApp/e42_xapp_api.h"
#include "rc_codec.h"
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    int64_t time_us, lease_us;
    unsigned cells;
    int done;
    double load[ORANGE_CMF_MAX_CELLS], pp[ORANGE_CMF_MAX_CELLS], rlf[ORANGE_CMF_MAX_CELLS];
} snapshot_t;
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed = PTHREAD_COND_INITIALIZER;
static snapshot_t latest;
static int pending;
extern int orange_control_xapp_api(global_e2_node_id_t*,uint32_t,void*);

static void receive_kpm(const sm_ag_if_rd_t* data) {
    if (data->type != INDICATION_MSG_AGENT_IF_ANS_V0 || data->ind.type != KPM_STATS_V3_0) return;
    const kpm_ind_msg_t* msg=&data->ind.kpm.ind.msg;
    if (msg->type != FORMAT_1_INDICATION_MESSAGE || msg->frm_1.meas_data_lst_len!=1) return;
    const kpm_ind_msg_format_1_t* format=&msg->frm_1;
    const meas_data_lst_t* row=&format->meas_data_lst[0];
    if (row->meas_record_len!=format->meas_info_lst_len) return;
    snapshot_t snapshot={0};
    unsigned required=0, masks[ORANGE_CMF_MAX_CELLS]={0};
    for (size_t i=0;i<format->meas_info_lst_len;++i) {
        const meas_type_t* type=&format->meas_info_lst[i].meas_type;
        if (type->type!=NAME_MEAS_TYPE || type->name.len>=128) return;
        char name[128]={0};memcpy(name,type->name.buf,type->name.len);
        const meas_record_lst_t* record=&row->meas_record_lst[i];
        double value;
        if (record->value==INTEGER_MEAS_VALUE) value=record->int_val;
        else if (record->value==REAL_MEAS_VALUE) value=record->real_val;
        else return;
        if (!isfinite(value)) return;
        if (!strcmp(name,"ORANGE.CMF.TimeUs")) {snapshot.time_us=llround(value);required|=1;}
        else if (!strcmp(name,"ORANGE.CMF.LeaseUs")) {snapshot.lease_us=llround(value);required|=2;}
        else if (!strcmp(name,"ORANGE.CMF.CellCount")) {snapshot.cells=(unsigned)value;required|=4;}
        else if (!strcmp(name,"ORANGE.CMF.Done")) snapshot.done=value!=0;
        else {
            unsigned cell=0;
            if (sscanf(name,"ORANGE.CMF.Load.%u",&cell)==1 && cell>0 && cell<=ORANGE_CMF_MAX_CELLS) {
                snapshot.load[cell-1]=value;masks[cell-1]|=1;
            } else if (sscanf(name,"ORANGE.CMF.PpRatio.%u",&cell)==1 && cell>0 && cell<=ORANGE_CMF_MAX_CELLS) {
                snapshot.pp[cell-1]=value;masks[cell-1]|=2;
            } else if (sscanf(name,"ORANGE.CMF.RlfRatio.%u",&cell)==1 && cell>0 && cell<=ORANGE_CMF_MAX_CELLS) {
                snapshot.rlf[cell-1]=value;masks[cell-1]|=4;
            }
        }
    }
    if (required!=7 || !snapshot.cells || snapshot.cells>ORANGE_CMF_MAX_CELLS || snapshot.lease_us<=0) return;
    if (!snapshot.done) for (unsigned c=0;c<snapshot.cells;++c) if (masks[c]!=7) return;
    pthread_mutex_lock(&mutex);
    latest=snapshot;pending=1;
    pthread_cond_signal(&changed);
    pthread_mutex_unlock(&mutex);
}

static kpm_sub_data_t subscription(const e2_node_connected_xapp_t* node) {
    const ric_report_style_item_t* report=NULL;
    for (size_t i=0;i<node->len_rf;++i) if (node->rf[i].id==2 && node->rf[i].defn.type==KPM_RAN_FUNC_DEF_E) {
        const kpm_ran_function_def_t* definition=&node->rf[i].defn.kpm;
        for (size_t j=0;j<definition->sz_ric_report_style_list;++j)
            if (definition->ric_report_style_list[j].report_style_type==0)
                report=&definition->ric_report_style_list[j];
    }
    if (!report || !report->meas_info_for_action_lst_len) {
        fprintf(stderr,"CMF KPM report style 1 is not advertised\n");exit(1);
    }
    kpm_sub_data_t sub={0};
    sub.ev_trg_def.type=FORMAT_1_RIC_EVENT_TRIGGER;
    sub.ev_trg_def.kpm_ric_event_trigger_format_1.report_period_ms=1000;
    sub.sz_ad=1;sub.ad=calloc(1,sizeof(kpm_act_def_t));
    sub.ad[0].type=FORMAT_1_ACTION_DEFINITION;
    sub.ad[0].frm_1.gran_period_ms=1000;
    sub.ad[0].frm_1.meas_info_lst_len=report->meas_info_for_action_lst_len;
    sub.ad[0].frm_1.meas_info_lst=calloc(sub.ad[0].frm_1.meas_info_lst_len,sizeof(meas_info_format_1_lst_t));
    for (size_t i=0;i<sub.ad[0].frm_1.meas_info_lst_len;++i) {
        meas_info_format_1_lst_t* measurement=&sub.ad[0].frm_1.meas_info_lst[i];
        measurement->meas_type.type=NAME_MEAS_TYPE;
        measurement->meas_type.name=copy_byte_array(report->meas_info_for_action_lst[i].name);
        measurement->label_info_lst_len=1;
        measurement->label_info_lst=calloc(1,sizeof(label_info_lst_t));
        measurement->label_info_lst[0].noLabel=calloc(1,sizeof(enum_value_e));
        *measurement->label_info_lst[0].noLabel=TRUE_ENUM_VALUE;
    }
    return sub;
}

static int send_command(global_e2_node_id_t* node, FILE* log, orange_cmf_wire command) {
    rc_ctrl_req_data_t request=orange_encode_control(&command);
    int answer=orange_control_xapp_api(node,3,&request);
    free_rc_ctrl_req_data(&request);
    if (answer<0) {fprintf(stderr,"No matching E2 control response received\n");exit(1);}
    if (command.parameter) {
        const char* names[]={"batch","TTT","Hysteresis","CIO"};
        fprintf(log,"%.6f,%s,%lld,%s,%.6f,%.6f\n",command.time_us/1e6,
                command.source==1?"MRO":"MLB",(long long)command.cell,names[command.parameter],
                command.value/(command.parameter==1?1e6:1e3),command.lease_us/1e6);
        fflush(log);
    }
    return answer;
}

static void send_radio_command(global_e2_node_id_t* node, FILE* log, orange_cmf_wire command) {
    static int known[ORANGE_CMF_MAX_CELLS][4];
    static int64_t applied[ORANGE_CMF_MAX_CELLS][4];
    unsigned c=command.cell-1,p=command.parameter;
    int changes=getenv("ORANGE_CMF_EMIT_CHANGES_ONLY")!=NULL;
    if (changes && known[c][p] && applied[c][p]==command.value) return;
    int answer=send_command(node,log,command);
    if (answer==1) {known[c][p]=1;applied[c][p]=command.value;}
}

int main(int argc,char** argv) {
    const char* role=getenv("ORANGE_CMF_ROLE");
    const char* logfile=getenv("ORANGE_CMF_SENT");
    if (!role || (strcmp(role,"MRO") && strcmp(role,"MLB")) || !logfile) {
        fprintf(stderr,"ORANGE_CMF_ROLE=MRO|MLB and ORANGE_CMF_SENT are required\n");return 1;
    }
    int source=!strcmp(role,"MRO")?1:2;
    FILE* log=fopen(logfile,"w");if (!log) return 1;
    fprintf(log,"time,source,cell,parameter,value,lease_s\n");fflush(log);
    fr_args_t args=init_fr_args(argc,argv);
    init_xapp_api(&args);
    e2_node_arr_xapp_t nodes={0};
    for (unsigned attempt=0;attempt<100;++attempt) {
        nodes=e2_nodes_xapp_api();
        if (nodes.len==1) break;
        free_e2_node_arr_xapp(&nodes);nodes=(e2_node_arr_xapp_t){0};usleep(100000);
    }
    if (nodes.len!=1) {fprintf(stderr,"Expected exactly one CMF E2 node\n");return 1;}
    kpm_sub_data_t sub=subscription(&nodes.n[0]);
    sm_ans_xapp_t handle=report_sm_xapp_api(&nodes.n[0].id,2,&sub,receive_kpm);
    free_kpm_sub_data(&sub);
    if (!handle.success) return 1;
    printf("[CMF-xApp] %s subscribed to KPM over E2\n",role);fflush(stdout);
    int64_t last=-1;
    while (1) {
        pthread_mutex_lock(&mutex);
        struct timespec deadline;clock_gettime(CLOCK_REALTIME,&deadline);deadline.tv_sec+=30;
        while (!pending) {
            if (pthread_cond_timedwait(&changed,&mutex,&deadline)) {
                fprintf(stderr,"Timeout waiting for CMF KPM indication\n");return 1;
            }
        }
        snapshot_t snapshot=latest;pending=0;pthread_mutex_unlock(&mutex);
        orange_cmf_wire command={.source=source,.time_us=snapshot.time_us,.lease_us=snapshot.lease_us};
        if (snapshot.done) {send_command(&nodes.n[0].id,log,command);break;}
        if (snapshot.time_us<=last) continue;
        last=snapshot.time_us;
        for (unsigned c=0;c<snapshot.cells;++c) {
            command.cell=c+1;
            if (source==1) {
                command.parameter=1;command.value=llround(1e6*orange_mro_ttt(snapshot.pp[c]));
                send_radio_command(&nodes.n[0].id,log,command);
                command.parameter=2;command.value=llround(1e3*orange_mro_hysteresis(snapshot.rlf[c]));
                send_radio_command(&nodes.n[0].id,log,command);
            } else {
                command.parameter=3;command.value=llround(1e3*orange_mlb_cio(snapshot.load[c]));
                send_radio_command(&nodes.n[0].id,log,command);
            }
        }
        command.cell=0;command.parameter=0;command.value=0;
        send_command(&nodes.n[0].id,log,command);
    }
    fclose(log);
    rm_report_sm_xapp_api(handle.u.handle);
    /*
     * The indication dispatcher can retain messages after the subscription
     * delete response.  try_stop_xapp_api() deliberately waits for that
     * queue to drain, but leaving this loop without stopping the FlexRIC
     * worker leaves the process alive forever.  Give it a short graceful
     * drain period, then stop the E2 worker and discard stale indications.
     */
    int stopped=0;
    for (unsigned i=0;i<30;++i) {
        if (try_stop_xapp_api()) {stopped=1;break;}
        usleep(100000);
    }
    if (!stopped) {
        fprintf(stderr,"[CMF-xApp] %s forcing shutdown with pending indications\n",role);
        orange_cmf_force_stop_xapp_api();
    }
    free_e2_node_arr_xapp(&nodes);
    printf("[CMF-xApp] %s finished\n",role);
    return 0;
}
