#include "wire.h"
#include "../include/cmf.hpp"
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <map>
#include <memory>
#include <mutex>

extern "C" double orange_mro_ttt(double ratio) { return orange::cmf::MroTtt(ratio); }
extern "C" double orange_mro_hysteresis(double ratio) { return orange::cmf::MroHysteresis(ratio); }
extern "C" double orange_mlb_cio(double load) { return orange::cmf::MlbCio(load); }

extern "C" int orange_cmf_decide(const char* node, unsigned xapp_id, const orange_cmf_wire* wire) {
    static std::mutex mutex;
    static std::map<std::string, std::unique_ptr<orange::cmf::Mitigator>> nodes;
    static std::map<std::pair<std::string,unsigned>,int64_t> roles;
    static std::ofstream log;
    std::lock_guard<std::mutex> lock(mutex);
    try {
        auto identity=std::make_pair(std::string(node),xapp_id);
        auto [owner,inserted]=roles.emplace(identity,wire->source);
        if (!inserted && owner->second != wire->source) return 0;
        if (wire->parameter==0) return 1; // Synchronization markers carry no radio parameter.
        if (!log.is_open()) {
            const char* path=std::getenv("ORANGE_CMF_AUDIT");
            if (!path) return 0;
            log.open(path);
            if (!log) return 0;
            log<<"time,source,cell,parameter,value,lease_s,accepted,conflict,competing_source,xapp_id,node\n";
            log<<std::setprecision(12);
        }
        auto& gate=nodes[node];
        if (!gate) {
            const char* mode=std::getenv("ORANGE_CMF_MODE");
            gate=std::make_unique<orange::cmf::Mitigator>(orange::cmf::ParseMode(mode?mode:"disabled"));
        }
        const char* parameters[]={"batch","TTT","Hysteresis","CIO"};
        orange::cmf::Command command{wire->source==1?"MRO":"MLB",static_cast<unsigned>(wire->cell),
            parameters[wire->parameter],wire->value/(wire->parameter==1?1e6:1e3),wire->time_us/1e6,wire->lease_us/1e6};
        auto decision=gate->Evaluate(command);
        log<<command.timestamp<<','<<command.source<<','<<command.cell<<','<<command.parameter<<','<<command.value
           <<','<<command.duration<<','<<decision.accepted<<','<<decision.conflict<<','<<decision.competingSource
           <<','<<xapp_id<<','<<node<<'\n';
        log.flush();
        return decision.accepted;
    } catch (const std::exception&) { return 0; }
}
