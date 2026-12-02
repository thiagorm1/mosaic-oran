"""Apply the small, opt-in FlexRIC interception hook to the pinned local checkout."""
from pathlib import Path
import re


def install(flexric: Path):
    handler = flexric / "src/ric/iApp/msg_handler_iapp.c"
    text = handler.read_text()
    marker = "/* Orange-Nuclear: CMF before E2 forwarding. */"
    if marker not in text:
        needle = "  assert(valid_global_e2_node(iapp, &e42_cr->id));"
        if text.count(needle) != 1:
            raise ValueError("Unexpected FlexRIC control handler; refusing an ambiguous patch")
        hook = '''
#ifdef ORANGE_CMF_ENABLED
  /* Orange-Nuclear: CMF before E2 forwarding. */
  if (e42_cr->ctrl_req.ric_id.ran_func_id == 3 && getenv("ORANGE_CMF_MODE")) {
    extern int orange_cmf_filter(unsigned, const char*, size_t, const uint8_t*, size_t, const uint8_t*);
    char node[128];
    snprintf(node, sizeof(node), "%u:%u:%u:%u:%u:%llu", (unsigned)e42_cr->id.type,
             e42_cr->id.plmn.mcc, e42_cr->id.plmn.mnc, e42_cr->id.plmn.mnc_digit_len,
             e42_cr->id.nb_id.nb_id, (unsigned long long)(e42_cr->id.cu_du_id ? *e42_cr->id.cu_du_id : 0));
    if (!orange_cmf_filter(e42_cr->xapp_id, node, e42_cr->ctrl_req.hdr.len, e42_cr->ctrl_req.hdr.buf,
                           e42_cr->ctrl_req.msg.len, e42_cr->ctrl_req.msg.buf)) {
      e2ap_msg_t blocked = {.type = RIC_CONTROL_FAILURE};
      blocked.u_msgs.ric_ctrl_fail.ric_id = e42_cr->ctrl_req.ric_id;
      blocked.u_msgs.ric_ctrl_fail.cause.present = CAUSE_RICREQUEST;
      blocked.u_msgs.ric_ctrl_fail.cause.ricRequest = CAUSE_RIC_CONTROL_MESSAGE_INVALID;
      return blocked;
    }
  }
#endif
'''
        handler.write_text(text.replace(needle, needle + "\n" + hook))
    # Include both client and RIC IDs in the transport diagnostics.
    text=handler.read_text()
    text=text.replace('printf("[iApp]: RIC_CONTROL_ACKNOWLEDGE tx\\n");',
        'printf("[iApp]: RIC_CONTROL_ACKNOWLEDGE tx xapp=%u request=%u ric=%u\\n", x.xapp_id, x.ric_id.ric_req_id, src->ric_id.ric_req_id);')
    text=text.replace('printf("[iApp]: E42_RIC_CONTROL_REQUEST rx\\n");',
        'printf("[iApp]: E42_RIC_CONTROL_REQUEST rx xapp=%u request=%u ric=%u\\n", e42_cr->xapp_id, e42_cr->ctrl_req.ric_id.ric_req_id, new_ric_id);')
    # Forwarding rewrites the incoming request ID; preserve the client ID in logs.
    text=text.replace('e42_cr->xapp_id, e42_cr->ctrl_req.ric_id.ric_req_id, new_ric_id);',
                      'e42_cr->xapp_id, xapp_ric_id.ric_id.ric_req_id, new_ric_id);')
    handler.write_text(text)
    # The iApp consumes one SCTP record per epoll wake-up, not until EAGAIN.
    # Edge triggering can strand a second queued record indefinitely. Match
    # the xApp/near-RIC level-triggered receive loops instead.
    asio=flexric / "src/ric/iApp/asio_iapp.c"
    text=asio.read_text()
    old="const int e_events = EPOLLIN | EPOLLET; // open for reading and edge triggered instead of level triggered"
    new="const int e_events = EPOLLIN; // Orange-Nuclear: level trigger for one-record receive loop"
    if new not in text:
        if text.count(old)!=1:
            raise ValueError("Unexpected FlexRIC iApp epoll configuration")
        asio.write_text(text.replace(old,new))
    cmake = flexric / "CMakeLists.txt"
    text = cmake.read_text()
    text = re.sub(r'(project\([^\n]*LANGUAGES C)\)', r'\1 CXX)', text, count=1)
    hook = '\nif(ORANGE_CMF_SOURCE_DIR)\n  include("${ORANGE_CMF_SOURCE_DIR}/flexric.cmake")\nendif()\n'
    if 'include("${ORANGE_CMF_SOURCE_DIR}/flexric.cmake")' not in text:
        text += hook
    cmake.write_text(text)
    api = flexric / "src/xApp/e42_xapp_api.c"
    text = api.read_text()
    if "orange_control_xapp_api(" not in text:
        api.write_text(text + '''
#ifdef ORANGE_CMF_ENABLED
int orange_control_xapp_api(global_e2_node_id_t* id,uint32_t ran_func_id,void* message) {
  extern int orange_control_sm_sync_xapp(e42_xapp_t*,global_e2_node_id_t*,uint16_t,void*);
  return orange_control_sm_sync_xapp(xapp,id,ran_func_id,message);
}
#endif
''')
    client = flexric / "src/xApp/e42_xapp.c"
    text = client.read_text()
    if "orange_control_sm_sync_xapp(" not in text:
        client.write_text(text + '''
#ifdef ORANGE_CMF_ENABLED
#include "control_sync.h"
int orange_control_sm_sync_xapp(e42_xapp_t* client,global_e2_node_id_t* id,uint16_t function,void* message) {
  ric_gen_id_t request=generate_ric_gen_id(client,RIC_CONTROL_PROCEDURE_ACTIVE,function,id,NULL);
  if (!orange_cmf_arm(request.ric_req_id)) return -1;
  send_control_request(client,id,request,message);
  int answer=orange_cmf_wait(request.ric_req_id,5000);
  if (answer>=0) rm_act_proc(&client->act_proc,request.ric_req_id);
  return answer;
}
#endif
''')
    replies = flexric / "src/xApp/msg_handler_xapp.c"
    text = replies.read_text()
    if "Orange-Nuclear: match control replies" not in text:
        text = '#ifdef ORANGE_CMF_ENABLED\n#include "control_sync.h"\n#endif\n' + text
        for function,variable,accepted in (("e2ap_handle_control_ack_xapp", "ack",1),
                                            ("e2ap_handle_control_failure_xapp","failure",0)):
            start=text.index("e2ap_msg_t "+function+"(")
            end=text.index("\n}",start)
            section=text[start:end]
            needle='  signal_sync_ui(&xapp->sync);'
            if section.count(needle)!=1:
                raise ValueError("Unexpected FlexRIC control reply handler")
            hook=f'''#ifdef ORANGE_CMF_ENABLED
  /* Orange-Nuclear: match control replies by request ID, including early replies. */
  if (orange_cmf_reply({variable}->ric_id.ric_req_id,{accepted})) {{
    e2ap_msg_t none = {{.type = NONE_E2_MSG_TYPE}};
    return none;
  }}
#endif
'''
            text=text[:start]+section.replace(needle,hook+needle)+text[end:]
        replies.write_text(text)
    # The transport can deliver an ACK before send() returns. Register timers
    # before sending, otherwise the RX thread removes a nonexistent event.
    text = replies.read_text()
    if "Orange-Nuclear: register before send" not in text:
        for function in ("e2ap_handle_e42_ric_control_request_xapp",
                         "e2ap_handle_e42_subscription_delete_request_xapp"):
            start=text.index("e2ap_msg_t "+function+"(")
            end=text.index("\n}",start)
            section=text[start:end]
            send="  e2ap_send_bytes_xapp(&xapp->ep, ba_msg);"
            register="  add_pending_event_xapp(xapp, &ev);"
            if section.count(send)!=1 or section.count(register)!=1:
                raise ValueError("Unexpected FlexRIC request ordering")
            section=section.replace(send,"").replace(register,register+"\n  /* Orange-Nuclear: register before send. */\n"+send)
            text=text[:start]+section+text[end:]
        replies.write_text(text)
    text = replies.read_text()
    if "Orange-Nuclear: setup timer before send" not in text:
        start=text.index("e2ap_msg_t e2ap_handle_e42_setup_request_xapp(")
        end=text.index("\n}",start)
        section=text[start:end]
        send="  e2ap_send_bytes_xapp(&xapp->ep, ba);"
        register="  add_pending_event_xapp(xapp, &x_ev);"
        if section.count(send)!=1 or section.count(register)!=1:
            raise ValueError("Unexpected FlexRIC setup ordering")
        section=section.replace(send,"").replace(register,register+"\n  /* Orange-Nuclear: setup timer before send. */\n"+send)
        replies.write_text(text[:start]+section+text[end:])
    # Optional shutdown diagnostics for long repeated experiments.
    text=client.read_text()
    marker="Orange-Nuclear: trace shutdown stages"
    if marker not in text:
        start=text.index("void free_e42_xapp(e42_xapp_t* xapp)")
        end=text.index("\n}",start)
        section=text[start:end]
        for action in ("xapp->stop_token = true;", "e2ap_free_ep_xapp(&xapp->ep);",
                       "free_reg_e2_node(&xapp->e2_nodes);", "free_plugin_ag(&xapp->plugin_ag);",
                       "free_plugin_ric(&xapp->plugin_ric);", "free_pending_events(&xapp->pending);",
                       "free_sync_ui(&xapp->sync);", "free_act_proc(&xapp->act_proc);",
                       "free_msg_dispatcher(&xapp->msg_disp);", "close_db_xapp(&xapp->db);", "free(xapp);"):
            label=action.split('(')[0].replace('"','')
            trace=f'if (getenv("ORANGE_CMF_TRACE_SHUTDOWN")) fprintf(stderr,"[CMF-stop] {label}\\n");'
            section=section.replace(action,trace+"\n  "+action)
        section=section.replace("{", "{\n  /* "+marker+" */",1)
        client.write_text(text[:start]+section+text[end:])
    text=client.read_text()
    if "Orange-Nuclear: explicit receiver shutdown wake" not in text:
        text='#ifdef ORANGE_CMF_ENABLED\n#include "shutdown_wake.h"\n#endif\n'+text
        needle='    int fd = event_asio_xapp(&xapp->io);'
        if text.count(needle)!=1:raise ValueError("Unexpected xApp receive loop")
        text=text.replace(needle,needle+"\n    if (xapp->stop_token) break; // stop before decoding the wake descriptor or a peer-close event")
        needle='  xapp->stop_token = true;'
        if text.count(needle)!=1:raise ValueError("Unexpected xApp stop token")
        text=text.replace(needle,needle+'''
#ifdef ORANGE_CMF_ENABLED
  /* Orange-Nuclear: explicit receiver shutdown wake. */
  int cmf_wake_fd=orange_cmf_wake_io(&xapp->io);
#endif
''')
        needle='  e2ap_free_ep_xapp(&xapp->ep);'
        text=text.replace(needle,'''#ifdef ORANGE_CMF_ENABLED
  rm_fd_asio_xapp(&xapp->io,cmf_wake_fd);
#endif
'''+needle)
        client.write_text(text)
    # FlexRIC's public try_stop_xapp_api() intentionally refuses to stop while
    # indication callbacks are queued.  During repeated CMF runs an E2 node can
    # disappear immediately after subscription deletion, leaving that queue
    # non-empty forever.  Provide a CMF-only finalizer that stops the receiver
    # first and lets the dispatcher discard those now-stale indications.
    api_header = flexric / "src/xApp/e42_xapp_api.h"
    text = api_header.read_text()
    if "orange_cmf_force_stop_xapp_api" not in text:
        needle = "bool try_stop_xapp_api(void);     \n"
        if text.count(needle) != 1:
            raise ValueError("Unexpected xApp API shutdown declaration")
        text = text.replace(needle, needle + "#ifdef ORANGE_CMF_ENABLED\nvoid orange_cmf_force_stop_xapp_api(void);\n#endif\n")
        api_header.write_text(text)
    api_source = flexric / "src/xApp/e42_xapp_api.c"
    text = api_source.read_text()
    if "void orange_cmf_force_stop_xapp_api(void)" not in text:
        needle = "e2_node_arr_xapp_t e2_nodes_xapp_api(void)\n"
        if text.count(needle) != 1:
            raise ValueError("Unexpected xApp API shutdown implementation")
        implementation = '''#ifdef ORANGE_CMF_ENABLED
void orange_cmf_force_stop_xapp_api(void)
{
  assert(xapp != NULL);
  free_e42_xapp(xapp);
  int const rc = pthread_join(thrd_xapp, NULL);
  assert(rc == 0);
  printf("[xApp]: Force-stopped with stale indications\\n");
}
#endif

'''
        text = text.replace(needle, implementation + needle)
        api_source.write_text(text)
    # A reply can arrive before the UI thread enters cond_wait_sync_ui. Consume
    # its flag after waiting, rather than erasing an already received reply.
    sync = flexric / "src/xApp/sync_ui.c"
    text = sync.read_text()
    if "Orange-Nuclear: preserve early replies" not in text:
        old = '  s->flag_sync = false;\n  s->msg_ack = false;\n  struct timespec ts = {0};'
        new = '  /* Orange-Nuclear: preserve early replies until consumed. */\n  struct timespec ts = {0};'
        if text.count(old) != 1:
            raise ValueError("Unexpected FlexRIC UI synchronization code")
        text = text.replace(old,new)
        old = '  pthread_mutex_unlock(&s->mtx_sync);\n\n  assert(s->msg_ack == true && "No response to subscription from the RIC received\\n" );'
        new = '''  assert(s->msg_ack == true && "No response to subscription from the RIC received\\n" );
  s->flag_sync = false;
  s->msg_ack = false;
  pthread_mutex_unlock(&s->mtx_sync);'''
        if text.count(old) != 1:
            raise ValueError("Unexpected FlexRIC UI reply consumption code")
        sync.write_text(text.replace(old,new))


def install_e2sim(e2sim: Path):
    socket = e2sim / "src/SCTP/e2sim_sctp.cpp"
    text = socket.read_text()
    if "Orange-Nuclear: low latency" not in text:
        needle = '  //Bind before connect\n  auto optval = 1;'
        if text.count(needle) != 1:
            raise ValueError("Unexpected E2SIM client socket code")
        text = text.replace(needle, '''  // Orange-Nuclear: low latency is enabled only for the CMF experiment.
  if (getenv("ORANGE_CMF_LOW_LATENCY")) {
    int enabled = 1;
    if (setsockopt(client_fd, IPPROTO_SCTP, SCTP_NODELAY, &enabled, sizeof(enabled)) != 0) {
      perror("SCTP_NODELAY"); exit(EXIT_FAILURE);
    }
  }
''' + needle)
        socket.write_text(text)
    loop = e2sim / "src/base/e2sim.cpp"
    text = loop.read_text()
    if "Orange-Nuclear: keep multi-xApp node" not in text:
        needle = 'if(e2ap_handle_sctp_data(client_fd, data_buf, this)) {'
        if text.count(needle) != 1:
            raise ValueError("Unexpected E2SIM subscription lifecycle code")
        text = text.replace(needle, needle + '''
              // Orange-Nuclear: keep multi-xApp node alive after one subscription is deleted.
              if (getenv("ORANGE_CMF_KEEP_E2_NODE")) continue;
''')
        loop.write_text(text)
