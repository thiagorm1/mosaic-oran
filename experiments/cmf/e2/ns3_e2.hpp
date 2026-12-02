#pragma once
#include "wire.h"
#include "ns3/oran-interface.h"
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <deque>
#include <set>
#include <stdexcept>
#include <type_traits>
#include "encode_e2apv1.hpp"

extern "C" {
#include "E2SM-KPM-IndicationMessage-Format1.h"
#include "E2SM-RC-ControlHeader.h"
#include "E2SM-RC-ControlHeader-Format1.h"
#include "E2SM-RC-ControlMessage.h"
#include "E2SM-RC-ControlMessage-Format1.h"
#include "E2SM-RC-ControlMessage-Format1-Item.h"
#include "RANParameter-ValueType-Choice-ElementFalse.h"
#include "RANParameter-Value.h"
#include "RANFunctionDefinition-Control.h"
#include "RANFunctionDefinition-Control-Item.h"
#include "RANFunctionDefinition-Control-Action-Item.h"
#include "ControlAction-RANParameter-Item.h"
}

namespace orange::cmf {
template<class T> T* Zero() { return static_cast<T*>(calloc(1,sizeof(T))); }
inline void Put(OCTET_STRING_t& target,const std::string& value) {
    target.size=value.size();target.buf=static_cast<uint8_t*>(malloc(value.size()));
    std::memcpy(target.buf,value.data(),value.size());
}
inline std::vector<uint8_t> Encode(asn_TYPE_descriptor_t& type,void* object) {
    auto encoded=asn_encode_to_new_buffer(nullptr,ATS_ALIGNED_BASIC_PER,&type,object);
    if (encoded.result.encoded<0) throw std::runtime_error(std::string("ASN.1 encode failed: ")+type.name);
    auto* data=static_cast<uint8_t*>(encoded.buffer);
    std::vector<uint8_t> result(data,data+encoded.result.encoded);free(data);return result;
}

struct E2Metrics { double load,pp,rlf; };

// One E2 node represents the simulated network; cell IDs are local to this node.
// ns-3 owns all radio state. The E2 I/O thread only places decoded controls in a queue.
class E2Link {
  public:
    explicit E2Link(unsigned cells,double timeout=20) : cellCount(cells), timeoutSeconds(timeout) {
        if (!cells || cells>ORANGE_CMF_MAX_CELLS) throw std::invalid_argument("E2 cell limit exceeded");
        // E2SIM's parameterized setup API takes raw gNB/PLMN bytes, not decimal text.
        termination=ns3::CreateObject<ns3::E2Termination>("127.0.0.1",36421,0,
            std::string("\0\0\0\x01",4),std::string("\0\xf1\x10",3));
        auto kpm=KpmDefinition();auto rc=RcDefinition();
        termination->RegisterKpmCallbackToE2Sm(2,kpm,[this](E2AP_PDU_t* pdu) {
            auto subscription=termination->ProcessRicSubscriptionRequest(pdu);
            std::lock_guard<std::mutex> lock(mutex);
            subscribers.push_back(subscription);changed.notify_all();
        });
        termination->RegisterSmCallbackToE2Sm(3,rc,[this](E2AP_PDU_t* pdu) {Receive(pdu);});
        termination->RegisterCallbackFunctionToE2Sm(1,[]{});
        termination->Start();
        std::cout<<"[CMF-E2] Endpoint started; waiting for two external xApp subscriptions\n"<<std::flush;
    }

    void Ready() {
        std::unique_lock<std::mutex> lock(mutex);
        if (!changed.wait_for(lock,std::chrono::duration<double>(timeoutSeconds),[&]{return subscribers.size()==2;}))
            throw std::runtime_error("E2 timeout waiting for MRO/MLB subscriptions");
    }

    std::vector<orange_cmf_wire> Exchange(int64_t timeUs,int64_t leaseUs,const std::vector<E2Metrics>& metrics,bool done=false) {
        std::cout<<"[CMF-E2] Snapshot time_us="<<timeUs<<" final="<<done<<'\n'<<std::flush;
        {
            std::lock_guard<std::mutex> lock(mutex);
            completed.clear();pending.clear();batchTime=timeUs;
        }
        Publish(timeUs,leaseUs,metrics,done);
        std::unique_lock<std::mutex> lock(mutex);
        if (!changed.wait_for(lock,std::chrono::duration<double>(timeoutSeconds),[&]{return completed.size()==2 || !error.empty();}))
            throw std::runtime_error("E2 timeout at time_us="+std::to_string(timeUs)+" final="+std::to_string(done)+
                " completed="+std::to_string(completed.size()));
        if (!error.empty()) throw std::runtime_error(error);
        return {pending.begin(),pending.end()};
    }

  private:
    unsigned cellCount;
    double timeoutSeconds;
    ns3::Ptr<ns3::E2Termination> termination;
    std::mutex mutex;
    std::condition_variable changed;
    std::vector<ns3::E2Termination::RicSubscriptionRequest_rval_s> subscribers;
    std::set<int64_t> completed;
    std::deque<orange_cmf_wire> pending;
    std::string error;
    int64_t batchTime=-1;
    unsigned sequence=0;

    std::vector<std::string> Names() const {
        std::vector<std::string> result={"ORANGE.CMF.TimeUs","ORANGE.CMF.LeaseUs","ORANGE.CMF.CellCount","ORANGE.CMF.Done"};
        for (unsigned cell=1;cell<=cellCount;++cell)
            for (auto metric:{"Load","PpRatio","RlfRatio"}) result.push_back(std::string("ORANGE.CMF.")+metric+"."+std::to_string(cell));
        return result;
    }
    ns3::Ptr<ns3::FunctionDescription> Function(std::vector<uint8_t> data) {
        auto result=ns3::Create<ns3::FunctionDescription>();
        result->m_size=data.size();result->m_buffer=malloc(data.size());
        memcpy(result->m_buffer,data.data(),data.size());return result;
    }
    ns3::Ptr<ns3::FunctionDescription> KpmDefinition() {
        E2SM_KPM_RANfunction_Description_t descriptor={};
        Put(descriptor.ranFunction_Name.ranFunction_ShortName,"ORAN-E2SM-KPM");
        Put(descriptor.ranFunction_Name.ranFunction_Description,"Orange CMF cell metrics");
        Put(descriptor.ranFunction_Name.ranFunction_E2SM_OID,"1.3.6.1.4.1.53148.1.2.2.2");
        descriptor.ric_EventTriggerStyle_List=Zero<std::remove_pointer_t<decltype(descriptor.ric_EventTriggerStyle_List)>>();
        auto trigger=Zero<RIC_EventTriggerStyle_Item_t>();
        trigger->ric_EventTriggerStyle_Type=1;trigger->ric_EventTriggerFormat_Type=1;
        Put(trigger->ric_EventTriggerStyle_Name,"Periodic");
        ASN_SEQUENCE_ADD(&descriptor.ric_EventTriggerStyle_List->list,trigger);
        descriptor.ric_ReportStyle_List=Zero<std::remove_pointer_t<decltype(descriptor.ric_ReportStyle_List)>>();
        auto style=Zero<RIC_ReportStyle_Item_t>();
        style->ric_ReportStyle_Type=1;style->ric_ActionFormat_Type=1;
        style->ric_IndicationHeaderFormat_Type=1;style->ric_IndicationMessageFormat_Type=1;
        Put(style->ric_ReportStyle_Name,"Orange CMF cell snapshots");
        for (auto name:Names()) {
            auto measurement=Zero<MeasurementInfo_Action_Item_t>();Put(measurement->measName,name);
            ASN_SEQUENCE_ADD(&style->measInfo_Action_List.list,measurement);
        }
        ASN_SEQUENCE_ADD(&descriptor.ric_ReportStyle_List->list,style);
        auto result=Function(Encode(asn_DEF_E2SM_KPM_RANfunction_Description,&descriptor));
        ASN_STRUCT_FREE_CONTENTS_ONLY(asn_DEF_E2SM_KPM_RANfunction_Description,&descriptor);
        return result;
    }
    ns3::Ptr<ns3::FunctionDescription> RcDefinition() {
        E2SM_RC_RANFunctionDefinition_t descriptor={};
        Put(descriptor.ranFunction_Name.ranFunction_ShortName,"ORAN-E2SM-RC");
        Put(descriptor.ranFunction_Name.ranFunction_Description,"Orange CMF experimental mobility profile");
        Put(descriptor.ranFunction_Name.ranFunction_E2SM_OID,"1.3.6.1.4.1.53148.1.2.2.3");
        descriptor.ranFunctionDefinition_Control=Zero<RANFunctionDefinition_Control_t>();
        auto style=Zero<RANFunctionDefinition_Control_Item_t>();
        style->ric_ControlStyle_Type=ORANGE_CMF_STYLE;
        Put(style->ric_ControlStyle_Name,"Orange CMF experimental mobility");
        style->ric_ControlHeaderFormat_Type=1;style->ric_ControlMessageFormat_Type=1;style->ric_ControlOutcomeFormat_Type=1;
        style->ric_ControlAction_List=Zero<std::remove_pointer_t<decltype(style->ric_ControlAction_List)>>();
        auto action=Zero<RANFunctionDefinition_Control_Action_Item_t>();
        action->ric_ControlAction_ID=ORANGE_CMF_ACTION;Put(action->ric_ControlAction_Name,"Apply CMF parameter or finish batch");
        action->ran_ControlActionParameters_List=Zero<std::remove_pointer_t<decltype(action->ran_ControlActionParameters_List)>>();
        const char* names[]={"Magic","Source","Cell","Parameter","ScaledValue","SimulationTimeUs","LeaseUs"};
        for (unsigned i=0;i<7;++i) {
            auto parameter=Zero<ControlAction_RANParameter_Item_t>();parameter->ranParameter_ID=100+i;
            Put(parameter->ranParameter_name,names[i]);
            ASN_SEQUENCE_ADD(&action->ran_ControlActionParameters_List->list,parameter);
        }
        ASN_SEQUENCE_ADD(&style->ric_ControlAction_List->list,action);
        ASN_SEQUENCE_ADD(&descriptor.ranFunctionDefinition_Control->ric_ControlStyle_List.list,style);
        auto result=Function(Encode(asn_DEF_E2SM_RC_RANFunctionDefinition,&descriptor));
        ASN_STRUCT_FREE_CONTENTS_ONLY(asn_DEF_E2SM_RC_RANFunctionDefinition,&descriptor);
        return result;
    }

    void Publish(int64_t timeUs,int64_t leaseUs,const std::vector<E2Metrics>& metrics,bool done) {
        E2SM_KPM_IndicationMessage_t message={};
        message.indicationMessage_formats.present=E2SM_KPM_IndicationMessage__indicationMessage_formats_PR_indicationMessage_Format1;
        auto format=Zero<E2SM_KPM_IndicationMessage_Format1_t>();
        message.indicationMessage_formats.choice.indicationMessage_Format1=format;
        format->measInfoList=Zero<MeasurementInfoList_t>();
        auto row=Zero<MeasurementDataItem_t>();
        ASN_SEQUENCE_ADD(&format->measData.list,row);
        std::vector<double> values={static_cast<double>(timeUs),static_cast<double>(leaseUs),static_cast<double>(cellCount),done?1.:0.};
        for (auto cell:metrics) {values.push_back(cell.load);values.push_back(cell.pp);values.push_back(cell.rlf);}
        auto names=Names();
        if (values.size()!=names.size()) throw std::runtime_error("Invalid CMF metric snapshot");
        for (unsigned i=0;i<values.size();++i) {
            auto info=Zero<MeasurementInfoItem_t>();
            info->measType.present=MeasurementType_PR_measName;Put(info->measType.choice.measName,names[i]);
            auto label=Zero<LabelInfoItem_t>();label->measLabel.noLabel=Zero<long>();*label->measLabel.noLabel=0;
            ASN_SEQUENCE_ADD(&info->labelInfoList.list,label);
            ASN_SEQUENCE_ADD(&format->measInfoList->list,info);
            auto record=Zero<MeasurementRecordItem_t>();
            record->present=MeasurementRecordItem_PR_real;record->choice.real=values[i];
            ASN_SEQUENCE_ADD(&row->measRecord.list,record);
        }
        auto buffer=Encode(asn_DEF_E2SM_KPM_IndicationMessage,&message);
        ASN_STRUCT_FREE_CONTENTS_ONLY(asn_DEF_E2SM_KPM_IndicationMessage,&message);
        ns3::KpmIndicationHeader::KpmRicIndicationHeaderValues headerValues={};
        headerValues.m_gnbId="1";headerValues.m_plmId="00101";
        headerValues.m_timestamp=std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
        ns3::KpmIndicationHeader header(ns3::KpmIndicationHeader::gNB,headerValues);
        for (const auto& subscription:subscribers) {
            E2AP_PDU_t pdu={};
            encoding::generate_e2apv1_indication_request_parameterized(&pdu,subscription.requestorId,subscription.instanceId,
                2,subscription.actionId,++sequence,static_cast<uint8_t*>(header.m_buffer),header.m_size,buffer.data(),buffer.size());
            // E2SIM's encoder consumes/frees the PDU contents during SendE2Message.
            termination->SendE2Message(&pdu);
        }
    }

    void Receive(E2AP_PDU_t* pdu) {
        if (pdu->present!=E2AP_PDU_PR_initiatingMessage || !pdu->choice.initiatingMessage) return;
        auto& request=pdu->choice.initiatingMessage->value.choice.RICcontrolRequest;
        OCTET_STRING_t* header=nullptr;OCTET_STRING_t* message=nullptr;
        for (int i=0;i<request.protocolIEs.list.count;++i) {
            auto ie=request.protocolIEs.list.array[i];
            switch (ie->value.present) {
                case RICcontrolRequest_IEs__value_PR_RICcontrolHeader:header=&ie->value.choice.RICcontrolHeader;break;
                case RICcontrolRequest_IEs__value_PR_RICcontrolMessage:message=&ie->value.choice.RICcontrolMessage;break;
                default:break;
            }
        }
        orange_cmf_wire wire={};
        bool valid=header && message && Decode(*header,*message,wire);
        {
            std::lock_guard<std::mutex> lock(mutex);
            if (!valid || wire.time_us!=batchTime) error="Invalid or stale E2 control received";
            else if (wire.parameter==0) {
                completed.insert(wire.source);
                std::cout<<"[CMF-E2] Batch end source="<<wire.source<<" time_us="<<wire.time_us<<'\n'<<std::flush;
            }
            else pending.push_back(wire);
            changed.notify_all();
        }
        // E2SIM automatically sends the one required control ACK after this callback.
        // Sending another ACK here would remove the same RIC pending transaction twice.
    }
    bool Decode(OCTET_STRING_t header,OCTET_STRING_t message,orange_cmf_wire& result) {
        E2SM_RC_ControlHeader_t* hdr=nullptr;E2SM_RC_ControlMessage_t* msg=nullptr;
        auto h=asn_decode(nullptr,ATS_ALIGNED_BASIC_PER,&asn_DEF_E2SM_RC_ControlHeader,reinterpret_cast<void**>(&hdr),header.buf,header.size);
        auto m=asn_decode(nullptr,ATS_ALIGNED_BASIC_PER,&asn_DEF_E2SM_RC_ControlMessage,reinterpret_cast<void**>(&msg),message.buf,message.size);
        bool valid=h.code==RC_OK && m.code==RC_OK && hdr && msg &&
            hdr->ric_controlHeader_formats.present==E2SM_RC_ControlHeader__ric_controlHeader_formats_PR_controlHeader_Format1 &&
            msg->ric_controlMessage_formats.present==E2SM_RC_ControlMessage__ric_controlMessage_formats_PR_controlMessage_Format1;
        int64_t values[7]={};unsigned mask=0;
        if (valid) {
            auto header1=hdr->ric_controlHeader_formats.choice.controlHeader_Format1;
            auto format=msg->ric_controlMessage_formats.choice.controlMessage_Format1;
            valid=header1 && format && header1->ric_Style_Type==ORANGE_CMF_STYLE &&
                header1->ric_ControlAction_ID==ORANGE_CMF_ACTION && format->ranP_List.list.count==7;
            if (valid) for (int i=0;i<format->ranP_List.list.count;++i) {
                auto item=format->ranP_List.list.array[i];
                if (!item || item->ranParameter_ID<100 || item->ranParameter_ID>106 ||
                    item->ranParameter_valueType.present!=RANParameter_ValueType_PR_ranP_Choice_ElementFalse) {valid=false;break;}
                auto choice=item->ranParameter_valueType.choice.ranP_Choice_ElementFalse;
                if (!choice || !choice->ranParameter_value || choice->ranParameter_value->present!=RANParameter_Value_PR_valueInt) {valid=false;break;}
                unsigned index=item->ranParameter_ID-100;
                if (mask&(1u<<index)) {valid=false;break;}
                values[index]=choice->ranParameter_value->choice.valueInt;mask|=1u<<index;
            }
        }
        if (hdr) ASN_STRUCT_FREE(asn_DEF_E2SM_RC_ControlHeader,hdr);
        if (msg) ASN_STRUCT_FREE(asn_DEF_E2SM_RC_ControlMessage,msg);
        valid=valid && mask==127 && values[0]==ORANGE_CMF_MAGIC && (values[1]==1 || values[1]==2) &&
            values[2]>=0 && values[2]<=cellCount && values[3]>=0 && values[3]<=3 && values[6]>0;
        if (valid) result={values[1],values[2],values[3],values[4],values[5],values[6]};
        return valid;
    }
};
} // namespace orange::cmf
