// System-level adaptation of Adamczyk & Kliks (2023), running on Orange's ns-3.
// Supports internal control and external FlexRIC/E2 xApps.
#include "ns3/core-module.h"
#include "ns3/mobility-module.h"
#include "ns3/propagation-module.h"
#include "ns3/network-module.h"
#include "cmf.hpp"
#include "ns3_e2.hpp"
#include <nlohmann/json.hpp>

#include <array>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <numeric>
#include <random>

using namespace ns3;
using nlohmann::json;
using namespace orange::cmf;

namespace {
constexpr double PI = 3.14159265358979323846;
struct Point { double x, y; };
double Cross(Point a, Point b, Point c) {
    return (b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);
}
std::vector<Point> Hull(std::vector<Point> points) {
    std::sort(points.begin(), points.end(), [](auto a, auto b) {
        return a.x < b.x || (a.x == b.x && a.y < b.y);
    });
    points.erase(std::unique(points.begin(), points.end(), [](auto a, auto b) {
        return std::abs(a.x-b.x)<1e-8 && std::abs(a.y-b.y)<1e-8;
    }), points.end());
    std::vector<Point> result;
    for (const auto& p : points) {
        while (result.size()>=2 && Cross(result[result.size()-2], result.back(), p)<=0) result.pop_back();
        result.push_back(p);
    }
    auto lower = result.size();
    for (int i=static_cast<int>(points.size())-2; i>=0; --i) {
        while (result.size()>lower && Cross(result[result.size()-2], result.back(), points[i])<=0) result.pop_back();
        result.push_back(points[i]);
    }
    result.pop_back();
    return result;
}
bool Inside(Point p, const std::vector<Point>& polygon) {
    for (unsigned i=0; i<polygon.size(); ++i)
        if (Cross(polygon[i], polygon[(i+1)%polygon.size()], p)<-1e-8) return false;
    return true;
}
double Uniform(std::mt19937_64& rng) { return std::generate_canonical<double,53>(rng); }
double Mw(double dbm) { return std::pow(10.0, dbm/10.0); }

struct Cell {
    Ptr<ConstantPositionMobilityModel> mobility;
    double cio=0, hysteresis=0, ttt=.064, used=0;
    std::deque<double> ho, pp, rlf;
};
struct User {
    Ptr<ConstantPositionMobilityModel> mobility;
    std::mt19937_64 movement, traffic, measurement;
    double direction=0, speed=0, rate=0, prbs=0;
    bool offered=false, connected=false, recovering=false;
    double nextRecovery=0;
    uint64_t generation=0;
    int cell=-1, candidate=-1, previousCell=-1;
    double candidateSince=0, lastHandover=-1e9, badSince=-1, interruptedUntil=0;
    std::vector<double> rx, sinr, measured, measurementError;
};

class Experiment {
  public:
    Experiment(json config, std::string mode, std::filesystem::path output)
        : cfg(std::move(config)), modeName(std::move(mode)), cmf(ParseMode(modeName)), out(std::move(output)) {}

    void Run() {
        Validate();
        std::filesystem::create_directories(out);
        traffic.open(out/"traffic.csv");traffic << "time,user,duration_s\n";
        events.open(out/"events.csv"); events << "time,event,user,source_cell,target_cell\n";
        commands.open(out/(External()?"applied-commands.csv":"commands.csv"));
        commands << "time,source,cell,parameter,value,lease_s,accepted,conflict,competing_source\n";
        kpis.open(out/"kpis.csv");
        kpis << "time,base_station_load,user_satisfaction,offered_user_satisfaction,active_users,offered_users\n";
        diagnostics.open(out/"diagnostics.csv");
        diagnostics << "time,coverage_fraction,connected_users,offered_users,connected_below_sensitivity,connected_below_sinr,mean_best_rx_dbm,mean_raw_load,saturated_cells\n";
        radioEvents.open(out/"radio-events.csv");
        radioEvents << "time,event,user,cause,best_rx_dbm,serving_rx_dbm,serving_sinr_db\n";
        parameters.open(out/"cells.csv"); parameters << "time,cell,load,cio_db,hysteresis_db,ttt_s\n";
        for (auto* file : {&events,&commands,&kpis,&parameters,&diagnostics,&radioEvents,&traffic}) *file << std::setprecision(12);
        BuildCells(); BuildUsers();
        pathloss=CreateObject<ThreeGppUmaPropagationLossModel>();
        pathloss->SetAttribute("Frequency", DoubleValue(D("frequency_hz")));
        pathloss->SetAttribute("ShadowingEnabled", BooleanValue(cfg.at("shadowing_enabled").get<bool>()));
        // Supplement uses hBS=10 m; 38.901 UMa is formally specified at 25 m.
        pathloss->SetAttribute("EnforceParameterRanges", BooleanValue(false));
        Ptr<ChannelConditionModel> condition;
        auto channel=cfg.value("channel_condition",std::string("uma"));
        if (channel=="uma") {
            auto probabilistic=CreateObject<ThreeGppUmaChannelConditionModel>();
            probabilistic->SetAttribute("UpdatePeriod",TimeValue(Seconds(D("channel_condition_update_s"))));
            condition=probabilistic;
        } else if (channel=="los") condition=CreateObject<AlwaysLosChannelConditionModel>();
        else if (channel=="nlos") condition=CreateObject<NeverLosChannelConditionModel>();
        else throw std::invalid_argument("channel_condition must be uma, los or nlos");
        pathloss->SetChannelConditionModel(condition);
        pathloss->AssignStreams(10000);
        condition->AssignStreams(20000);
        Measure();
        if (External()) {e2=new E2Link(cells.size());e2->Ready();}
        for (unsigned u=0; u<users.size(); ++u) {
            if (cfg.value("arrival_clock",std::string("idle"))=="independent")
                Simulator::Schedule(Seconds(Interarrival(users[u])), &Experiment::TrafficArrival, this, u);
            else Simulator::Schedule(Seconds(Interarrival(users[u])), &Experiment::StartCall, this, u);
        }
        Simulator::ScheduleNow(&Experiment::Control,this);
        Simulator::ScheduleNow(&Experiment::Sample,this);
        Simulator::Schedule(Seconds(D("mobility_step_s")),&Experiment::Tick,this);
        Simulator::Stop(Seconds(D("duration_s")+1e-8));
        Simulator::Run();
        if (External()) {
            e2->Exchange(std::llround(Now()*1e6),std::llround(D("control_lease_s")*1e6),Metrics(),true);
            std::this_thread::sleep_for(std::chrono::seconds(1));
        }
        events.close(); commands.close(); kpis.close(); parameters.close(); diagnostics.close(); radioEvents.close(); traffic.close();
        json metadata={
            {"backend",External()?"ns3-flexric-e2-system-level-adaptation":"ns3-system-level-adaptation"},
            {"external_flexric",External()}, {"e2_transport",External()},
            {"mode",modeName}, {"config",cfg}, {"base_stations",cells.size()},
            {"measurement_window","warmup_s <= time <= duration_s"},
            {"metrics_definition",{
                {"user_satisfaction","mean min(allocated_rate/demand,1) over admitted active calls; sampled mean after warmup"},
                {"offered_user_satisfaction","same metric including blocked/dropped offered calls as zero"},
                {"base_station_load","mean min(required PRBs / configured PRBs,1) over all cells"},
                {"call_blockages","one event per rejected call start, not per scheduler tick"},
                {"radio_link_failures","one event per sustained SINR/sensitivity outage; no repeated failures after disconnect"},
                {"handovers","successful changes of serving cell after sustained A3 condition and resource admission"},
                {"ping_pong_handovers","immediate A-to-B-to-A reversal within ping_pong_window_s"}
            }},
            {"assumptions",{
                External()?"External MRO/MLB xApps use KPM and an experimental RC mobility profile over E2; CMF gates controls in FlexRIC.":"Logical xApps and CMF are in-process; no E2 transport in this backend.",
                "Resource-level rate model uses Shannon efficiency with configurable gap/cap and effective spatial rank; no packet PHY/MAC/RLC.",
                "Coverage polygon is the convex hull of hex-cell footprints; original polygon coordinates were not supplied.",
                "Positive CIO is a serving/target score penalty, discouraging association to an overloaded cell.",
                "Controller cadence, leases, RLF thresholds, scheduler and satisfaction definition were not released by the authors.",
                "The supplement gives incompatible Poisson mean=20s and stddev=3s; poisson uses exponential gaps (stddev=20s), normal is an alternative.",
                "measurement_noise_std_db optionally adds correlated synthetic uncertainty to association/A3 measurements only; physical SINR, coverage and rate calculations use unperturbed propagation. This is a calibrated hypothesis, not an author-supplied channel.",
                "control_emit_changes_only optionally sends controls only when the desired parameter differs from its applied value; it avoids renewing leases with repeated unchanged writes.",
                "planning_margins_in_signal=false treats slow-fading and interference margins as planning allowances, excluded from instantaneous received power; published margin numbers stay in config.",
                "handover_admission=coverage permits handover resource oversubscription; call admission still requires free PRBs. recover_after_rlf optionally retries an ongoing dropped call without adding offered calls.",
                "arrival_clock=idle waits for nominal duration even after blockage; independent schedules every request independently and ignores arrivals during an active connection. These semantics are hypotheses; traffic.csv retains all exogenous durations for workload pairing.",
                "UMa is evaluated at the supplement's 10m BS height, outside its nominal 25m height; this is an explicit extrapolation.",
                "Handover timers and radio link checks are quantized to mobility_step_s; fixed margins replace random shadowing by default."
            }}
        };
        std::ofstream(out/"metadata.json") << metadata.dump(2) << '\n';
        Simulator::Destroy();
        std::cout << "CMF experiment finished: mode="<<modeName<<" users="<<users.size()
                  <<" cells="<<cells.size()<<" duration="<<D("duration_s")<<" output="<<out<<'\n';
    }

  private:
    json cfg;
    std::string modeName;
    Mitigator cmf;
    std::filesystem::path out;
    std::vector<Cell> cells;
    std::vector<User> users;
    std::vector<Point> boundary;
    NodeContainer nodes;
    Ptr<ThreeGppUmaPropagationLossModel> pathloss;
    std::ofstream events, commands, kpis, parameters, diagnostics, radioEvents, traffic;
    E2Link* e2=nullptr; // The E2 receiver has process lifetime; the process closes its SCTP socket.
    bool External() const {return cfg.value("control_backend",std::string("internal"))=="e2";}
    double D(const std::string& key) const { return cfg.at(key).get<double>(); }
    double Now() const { return Simulator::Now().GetSeconds(); }
    bool Continue(double after) const { return Now()+after<=D("duration_s")+1e-9; }

    void Validate() const {
        auto backend=cfg.value("control_backend",std::string("internal"));
        if (backend!="internal" && backend!="e2") throw std::invalid_argument("Unknown control backend");
        if (!std::isfinite(cfg.value("measurement_noise_std_db",0.0)) || cfg.value("measurement_noise_std_db",0.0)<0 ||
            !std::isfinite(cfg.value("measurement_noise_correlation_s",.25)) || cfg.value("measurement_noise_correlation_s",.25)<=0)
            throw std::invalid_argument("Invalid measurement perturbation parameters");
        auto clock=cfg.value("arrival_clock",std::string("idle"));
        if (clock!="idle" && clock!="independent") throw std::invalid_argument("Invalid arrival_clock");
        auto admission=cfg.value("handover_admission",std::string("capacity"));
        if (admission!="capacity" && admission!="coverage") throw std::invalid_argument("Invalid handover_admission");
        if (!std::isfinite(cfg.value("recovery_retry_s",1.0)) || cfg.value("recovery_retry_s",1.0)<=0)
            throw std::invalid_argument("Invalid recovery_retry_s");
        if (D("duration_s")<=D("warmup_s") || D("warmup_s")<0 || D("users")<1 ||
            D("users")!=std::floor(D("users")) || D("hex_rings")<0 || D("hex_rings")>4)
            throw std::invalid_argument("Invalid duration, warmup, user count or hex rings");
        for (auto key : {"duration_s","mobility_step_s","controller_period_s","sample_period_s",
                         "prbs","inter_site_distance_m","frequency_hz","bandwidth_hz","control_lease_s",
                         "interarrival_mean_s","call_duration_mean_s","rlf_duration_s","history_window_s",
                         "spectral_efficiency_gap","max_spectral_efficiency","mimo_layers"})
            if (!std::isfinite(D(key)) || D(key)<=0) throw std::invalid_argument(std::string("Invalid ")+key);
        if (D("mobility_step_s")>D("duration_s")) throw std::invalid_argument("Step exceeds duration");
        if (D("pedestrian_fraction")<0 || D("pedestrian_fraction")>1 ||
            D("direction_change_probability")<0 || D("direction_change_probability")>1)
            throw std::invalid_argument("Invalid mobility probabilities");
        auto probs=cfg.at("profile_probabilities").get<std::vector<double>>();
        auto rates=cfg.at("profile_rates_bps").get<std::vector<double>>();
        if (probs.size()!=3 || rates.size()!=3 ||
            std::abs(std::accumulate(probs.begin(),probs.end(),0.0)-1)>1e-9 ||
            std::any_of(probs.begin(),probs.end(),[](double x){return !std::isfinite(x)||x<0;}) ||
            std::any_of(rates.begin(),rates.end(),[](double x){return !std::isfinite(x)||x<=0;}))
            throw std::invalid_argument("Invalid user profile distribution");
        if (cfg.at("arrival_distribution")!="poisson" && cfg.at("arrival_distribution")!="normal")
            throw std::invalid_argument("arrival_distribution must be poisson or normal");
    }

    void BuildCells() {
        std::ofstream positions(out/"topology.csv"); positions << "cell,x_m,y_m,z_m\n";
        std::vector<Point> vertices;
        const int rings=cfg.at("hex_rings").get<int>();
        double distance=D("inter_site_distance_m");
        for (int q=-rings;q<=rings;++q) for (int r=-rings;r<=rings;++r) {
            if (std::abs(q+r)>rings) continue;
            double x=distance*(q+.5*r), y=distance*std::sqrt(3.)*.5*r;
            Cell c; c.mobility=CreateObject<ConstantPositionMobilityModel>();
            auto node=CreateObject<Node>(); node->AggregateObject(c.mobility); nodes.Add(node);
            c.mobility->SetPosition(Vector(x,y,D("bs_height_m")));
            c.cio=D("initial_cio_db"); c.hysteresis=D("initial_hysteresis_db"); c.ttt=D("initial_ttt_s");
            cells.push_back(c);
            positions<<cells.size()<<','<<x<<','<<y<<','<<D("bs_height_m")<<'\n';
            for (unsigned i=0;i<6;++i) {
                double angle=(30.+60*i)*PI/180.;
                vertices.push_back({x+distance/std::sqrt(3.)*std::cos(angle),
                                    y+distance/std::sqrt(3.)*std::sin(angle)});
            }
        }
        boundary=Hull(vertices);
        std::ofstream polygon(out/"boundary.csv"); polygon<<"x_m,y_m\n";
        for (auto point:boundary) polygon<<point.x<<','<<point.y<<'\n';
    }

    void BuildUsers() {
        std::ofstream positions(out/"users.csv");
        positions << "user,x_m,y_m,speed_mps,demand_bps\n";
        double xMin=1e9,xMax=-1e9,yMin=1e9,yMax=-1e9;
        for (auto p:boundary) {xMin=std::min(xMin,p.x);xMax=std::max(xMax,p.x);yMin=std::min(yMin,p.y);yMax=std::max(yMax,p.y);}
        const auto seed=cfg.at("seed").get<uint64_t>();
        const auto run=cfg.at("rng_run").get<uint64_t>();
        auto probs=cfg.at("profile_probabilities").get<std::vector<double>>();
        auto rates=cfg.at("profile_rates_bps").get<std::vector<double>>();
        for (unsigned u=0;u<cfg.at("users").get<unsigned>();++u) {
            User user;
            user.movement.seed(seed+run*1000003ULL+u*17ULL);
            user.traffic.seed(seed+run*2000003ULL+u*31ULL);
            user.measurement.seed(seed+run*3000017ULL+u*47ULL);
            Point p;
            do {p={xMin+Uniform(user.movement)*(xMax-xMin),yMin+Uniform(user.movement)*(yMax-yMin)};} while (!Inside(p,boundary));
            user.mobility=CreateObject<ConstantPositionMobilityModel>();
            auto node=CreateObject<Node>(); node->AggregateObject(user.mobility); nodes.Add(node);
            user.mobility->SetPosition(Vector(p.x,p.y,D("ue_height_m")));
            user.direction=2*PI*Uniform(user.movement);
            user.speed=Uniform(user.movement)<D("pedestrian_fraction")?D("pedestrian_speed_mps"):D("vehicle_speed_mps");
            double draw=Uniform(user.movement);
            user.rate=rates[draw<probs[0]?0:(draw<probs[0]+probs[1]?1:2)];
            user.rx.resize(cells.size());user.sinr.resize(cells.size());
            user.measured.resize(cells.size());user.measurementError.resize(cells.size());
            positions<<u+1<<','<<p.x<<','<<p.y<<','<<user.speed<<','<<user.rate<<'\n';
            users.push_back(std::move(user));
        }
    }

    double PositiveNormal(User& u, double mean, double stddev) {
        if (stddev<0) throw std::invalid_argument("Negative standard deviation");
        if (stddev==0) return mean;
        std::normal_distribution<double> distribution(mean,stddev);
        double v;
        do {v=distribution(u.traffic);} while (v<=0);
        return v;
    }
    double Interarrival(User& u) {
        if (cfg.at("arrival_distribution")=="poisson")
            return std::max(1e-6,std::exponential_distribution<double>(1/D("interarrival_mean_s"))(u.traffic));
        return PositiveNormal(u,D("interarrival_mean_s"),D("interarrival_stddev_s"));
    }

    void Measure() {
        double losses=D("bs_cable_loss_db")+D("body_loss_db")+D("slow_fading_margin_db")+
                      D("foliage_loss_db")+D("interference_margin_db")+D("rain_margin_db");
        // Planning margins represent conservative coverage allowance, not
        // necessarily attenuation of every instantaneous propagation sample.
        if (!cfg.value("slow_fading_margin_in_signal",cfg.value("planning_margins_in_signal",true)))
            losses-=D("slow_fading_margin_db");
        if (!cfg.value("interference_margin_in_signal",cfg.value("planning_margins_in_signal",true)))
            losses-=D("interference_margin_db");
        double power=D("tx_power_dbm")+D("bs_antenna_gain_db")-losses;
        double noise=Mw(-174+10*std::log10(D("bandwidth_hz"))+D("noise_figure_db"));
        double sigma=cfg.value("measurement_noise_std_db",0.0);
        double rho=sigma>0?std::exp(-D("mobility_step_s")/cfg.value("measurement_noise_correlation_s",.25)):0;
        for (auto& u:users) {
            std::normal_distribution<double> gaussian(0,1);
            double interference=noise;
            for (unsigned c=0;c<cells.size();++c) {
                u.rx[c]=pathloss->CalcRxPower(power,cells[c].mobility,u.mobility);
                if (sigma>0) {
                    u.measurementError[c]=rho*u.measurementError[c]+sigma*std::sqrt(1-rho*rho)*gaussian(u.measurement);
                }
                u.measured[c]=u.rx[c]+u.measurementError[c];
                // Small reference-signal floor plus load-coupled data interference.
                interference+=Mw(u.rx[c])*std::max(.05,std::min(1.,cells[c].used/D("prbs")));
            }
            for (unsigned c=0;c<cells.size();++c) {
                double signal=Mw(u.rx[c]);
                double own=signal*std::max(.05,std::min(1.,cells[c].used/D("prbs")));
                u.sinr[c]=10*std::log10(signal/std::max(noise,interference-own));
            }
        }
    }

    double Required(const User& u, int c) const {
        double efficiency=std::min(D("max_spectral_efficiency"),
            std::log2(1+std::pow(10.,u.sinr[c]/10.)/D("spectral_efficiency_gap")));
        double capacity=D("mimo_layers")*D("subcarriers_per_prb")*D("subcarrier_spacing_hz")*efficiency;
        return std::min(1e8,std::ceil(u.rate/std::max(capacity,1.)));
    }

    void RecomputeLoads() {
        for (auto& c:cells) c.used=0;
        for (auto& u:users) if (u.connected) {
            u.prbs=Required(u,u.cell);
            cells[u.cell].used+=u.prbs;
        }
    }

    bool Admit(User& u, bool diagnose=true) {
        std::vector<int> candidates(cells.size());std::iota(candidates.begin(),candidates.end(),0);
        std::stable_sort(candidates.begin(),candidates.end(),[&](int a,int b) {
            return u.measured[a]-cells[a].cio>u.measured[b]-cells[b].cio;
        });
        for (int c:candidates) {
            double prbs=Required(u,c);
            if (u.rx[c]>=D("receiver_sensitivity_dbm") && cells[c].used+prbs<=D("prbs")) {
                u.connected=true;u.cell=c;u.prbs=prbs;cells[c].used+=prbs;u.badSince=-1;
                return true;
            }
        }
        if (!diagnose) return false;
        double best=*std::max_element(u.rx.begin(),u.rx.end());
        radioEvents<<Now()<<",call_blockage,"<<(&u-users.data()+1)<<','
                   <<(best<D("receiver_sensitivity_dbm")?"no_coverage":"no_capacity")
                   <<','<<best<<",nan,nan\n";
        return false;
    }

    void Event(const std::string& kind,unsigned u,int source,int target=-1) {
        events<<Now()<<','<<kind<<','<<u+1<<','<<source+1<<','<<target+1<<'\n';
    }
    void BeginCall(unsigned id,double duration) {
        auto& u=users[id];u.recovering=false;u.offered=true;u.candidate=-1;u.previousCell=-1;
        ++u.generation;
        Event("call_attempt",id,-1);
        if (!Admit(u)) Event("call_blockage",id,-1);
        else Event("call_admitted",id,-1,u.cell);
        if (Continue(duration)) Simulator::Schedule(Seconds(duration),&Experiment::EndCall,this,id,u.generation);
    }
    void StartCall(unsigned id) {
        auto& u=users[id];
        double duration=PositiveNormal(u,D("call_duration_mean_s"),D("call_duration_stddev_s"));
        double next=duration+Interarrival(u);
        traffic<<Now()<<','<<id+1<<','<<duration<<'\n';
        BeginCall(id,duration);
        if (Continue(next)) Simulator::Schedule(Seconds(next),&Experiment::StartCall,this,id);
    }
    void TrafficArrival(unsigned id) {
        auto& u=users[id];
        // Draw every request independently of admission, including requests
        // arriving during an existing connection, to preserve exogenous demand.
        double duration=PositiveNormal(u,D("call_duration_mean_s"),D("call_duration_stddev_s"));
        double next=Interarrival(u);
        traffic<<Now()<<','<<id+1<<','<<duration<<'\n';
        Event("traffic_arrival",id,-1);
        if (!u.connected) BeginCall(id,duration);
        else Event("traffic_busy",id,u.cell);
        if (Continue(next)) Simulator::Schedule(Seconds(next),&Experiment::TrafficArrival,this,id);
    }
    void EndCall(unsigned id,uint64_t generation) {
        auto& u=users[id];
        // A failed request can be superseded by a later request before its
        // nominal duration expires. Its stale end event must not end the new call.
        if (generation!=u.generation) return;
        if (cfg.value("arrival_clock",std::string("idle"))=="independent") Event("call_ended",id,u.connected?u.cell:-1);
        if (u.connected) cells[u.cell].used=std::max(0.,cells[u.cell].used-u.prbs);
        u.recovering=false;u.connected=false;u.offered=false;u.candidate=-1;u.badSince=-1;
    }

    void Tick() {
        const double dt=D("mobility_step_s");
        for (auto& u:users) {
            auto p=u.mobility->GetPosition();
            if (Uniform(u.movement)<D("direction_change_probability")) u.direction=2*PI*Uniform(u.movement);
            Point next;
            unsigned tries=0;
            while (true) {
                next={p.x+u.speed*dt*std::cos(u.direction),p.y+u.speed*dt*std::sin(u.direction)};
                if (Inside(next,boundary)) break;
                u.direction=2*PI*Uniform(u.movement);
                if (++tries==100) {next={p.x,p.y};break;}
            }
            u.mobility->SetPosition(Vector(next.x,next.y,p.z));
        }
        Measure(); RecomputeLoads();
        for (unsigned id=0;id<users.size();++id) {
            auto& u=users[id];
            if (u.recovering && u.offered && !u.connected && Now()>=u.nextRecovery) {
                u.nextRecovery=Now()+cfg.value("recovery_retry_s",1.0);
                if (Admit(u,false)) {
                    u.recovering=false;u.previousCell=-1;u.lastHandover=-1e9;u.candidate=-1;
                    Event("connection_recovered",id,-1,u.cell);
                }
            }
            if (!u.connected) continue;
            int source=u.cell, best=source;
            for (unsigned c=0;c<cells.size();++c)
                if (u.measured[c]-cells[c].cio>u.measured[best]-cells[best].cio) best=c;
            if (best!=source && u.measured[best]-cells[best].cio > u.measured[source]-cells[source].cio+cells[source].hysteresis) {
                if (u.candidate!=best) {u.candidate=best;u.candidateSince=Now();}
                if (Now()-u.candidateSince+1e-9>=cells[source].ttt &&
                    u.rx[best]>=D("receiver_sensitivity_dbm") &&
                    (cfg.value("handover_admission",std::string("capacity"))=="coverage" ||
                     cells[best].used+Required(u,best)<=D("prbs"))) {
                    cells[source].used=std::max(0.,cells[source].used-u.prbs);
                    u.prbs=Required(u,best);cells[best].used+=u.prbs;
                    cells[source].ho.push_back(Now()); Event("handover",id,source,best);
                    if (best==u.previousCell && Now()-u.lastHandover<=D("ping_pong_window_s")) {
                        cells[source].pp.push_back(Now());Event("ping_pong_handover",id,source,best);
                    }
                    u.previousCell=source;u.lastHandover=Now();u.cell=best;u.candidate=-1;
                    u.interruptedUntil=Now()+D("handover_interruption_s");
                }
            } else u.candidate=-1;
            if (u.rx[u.cell]<D("receiver_sensitivity_dbm") || u.sinr[u.cell]<D("rlf_sinr_threshold_db")) {
                if (u.badSince<0) u.badSince=Now();
                if (Now()-u.badSince+1e-9>=D("rlf_duration_s")) {
                    bool coverage=u.rx[u.cell]<D("receiver_sensitivity_dbm");
                    bool sinr=u.sinr[u.cell]<D("rlf_sinr_threshold_db");
                    radioEvents<<Now()<<",radio_link_failure,"<<id+1<<','
                        <<(coverage?(sinr?"coverage_and_sinr":"coverage"):"sinr")<<','
                        <<*std::max_element(u.rx.begin(),u.rx.end())<<','<<u.rx[u.cell]<<','<<u.sinr[u.cell]<<'\n';
                    int old=u.cell;cells[old].rlf.push_back(Now());Event("radio_link_failure",id,old);
                    cells[old].used=std::max(0.,cells[old].used-u.prbs);
                    u.connected=false;u.candidate=-1;u.badSince=-1;
                    u.recovering=cfg.value("recover_after_rlf",false);
                    u.nextRecovery=Now()+cfg.value("recovery_retry_s",1.0);
                    // Recovery is an optional model assumption, not a new offered call.
                }
            } else u.badSince=-1;
        }
        if (Continue(dt)) Simulator::Schedule(Seconds(dt),&Experiment::Tick,this);
    }

    void Apply(const Command& command) {
        if (cfg.value("control_emit_changes_only",false)) {
            const auto& c=cells[command.cell-1];
            double previous=command.parameter=="TTT"?c.ttt:command.parameter=="Hysteresis"?c.hysteresis:c.cio;
            if (previous==command.value) return;
        }
        auto decision=cmf.Evaluate(command);
        commands<<Now()<<','<<command.source<<','<<command.cell<<','<<command.parameter<<','<<command.value
                <<','<<command.duration<<','<<decision.accepted<<','<<decision.conflict<<','<<decision.competingSource<<'\n';
        if (!decision.accepted) return;
        auto& c=cells[command.cell-1];
        if (command.parameter=="TTT") c.ttt=command.value;
        else if (command.parameter=="Hysteresis") c.hysteresis=command.value;
        else if (command.parameter=="CIO") c.cio=command.value;
    }
    void Control() {
        if (External()) {
            for (auto& c:cells) for (auto* history:{&c.ho,&c.pp,&c.rlf})
                while (!history->empty() && history->front()<Now()-D("history_window_s")) history->pop_front();
            auto received=e2->Exchange(std::llround(Now()*1e6),std::llround(D("control_lease_s")*1e6),Metrics());
            const char* names[]={"batch","TTT","Hysteresis","CIO"};
            for (const auto& wire:received) {
                if (wire.cell<1 || wire.cell>static_cast<int64_t>(cells.size())) throw std::runtime_error("Invalid E2 cell");
                auto& c=cells[wire.cell-1];
                double value=wire.value/(wire.parameter==1?1e6:1e3);
                if (wire.parameter==1) c.ttt=value;
                else if (wire.parameter==2) c.hysteresis=value;
                else if (wire.parameter==3) c.cio=value;
                else throw std::runtime_error("Invalid E2 parameter");
                commands<<Now()<<','<<(wire.source==1?"MRO":"MLB")<<','<<wire.cell<<','<<names[wire.parameter]<<','
                        <<value<<','<<wire.lease_us/1e6<<",1,none,\n";
            }
            if (Continue(D("controller_period_s"))) Simulator::Schedule(Seconds(D("controller_period_s")),&Experiment::Control,this);
            return;
        }
        for (unsigned index=0;index<cells.size();++index) {
            auto& c=cells[index];
            for (auto* history:{&c.ho,&c.pp,&c.rlf})
                while (!history->empty() && history->front()<Now()-D("history_window_s")) history->pop_front();
            double ho=c.ho.size();
            Apply({"MRO",index+1,"TTT",MroTtt(ho?c.pp.size()/ho:0),Now(),D("control_lease_s")});
            Apply({"MRO",index+1,"Hysteresis",MroHysteresis(ho?c.rlf.size()/ho:0),Now(),D("control_lease_s")});
            Apply({"MLB",index+1,"CIO",MlbCio(c.used/D("prbs")),Now(),D("control_lease_s")});
        }
        if (Continue(D("controller_period_s")))
            Simulator::Schedule(Seconds(D("controller_period_s")),&Experiment::Control,this);
    }
    void Sample() {
        double load=0,satisfaction=0;
        unsigned active=0,offered=0;
        for (unsigned index=0;index<cells.size();++index) {
            auto& c=cells[index];double util=std::min(1.,c.used/D("prbs"));load+=util;
            parameters<<Now()<<','<<index+1<<','<<util<<','<<c.cio<<','<<c.hysteresis<<','<<c.ttt<<'\n';
        }
        for (auto& u:users) {
            if (u.offered) ++offered;
            if (!u.connected) continue;
            ++active;
            if (Now()>=u.interruptedUntil)
                satisfaction+=std::min(1.,D("prbs")/std::max(1.,cells[u.cell].used));
        }
        double bestRx=0,rawLoad=0;
        unsigned covered=0,belowRx=0,belowSinr=0,saturated=0;
        for (const auto& u:users) {
            double best=*std::max_element(u.rx.begin(),u.rx.end());
            bestRx+=best;
            if (best>=D("receiver_sensitivity_dbm")) ++covered;
            if (u.connected) {
                if (u.rx[u.cell]<D("receiver_sensitivity_dbm")) ++belowRx;
                if (u.sinr[u.cell]<D("rlf_sinr_threshold_db")) ++belowSinr;
            }
        }
        for (const auto& c:cells) {rawLoad+=c.used/D("prbs");if (c.used>=D("prbs")) ++saturated;}
        diagnostics<<Now()<<','<<double(covered)/users.size()<<','<<active<<','<<offered<<','
                   <<belowRx<<','<<belowSinr<<','<<bestRx/users.size()<<','<<rawLoad/cells.size()<<','<<saturated<<'\n';
        kpis<<Now()<<','<<load/cells.size()<<',';
        if (active) kpis<<satisfaction/active; else kpis<<"nan";
        kpis<<',';
        if (offered) kpis<<satisfaction/offered; else kpis<<"nan";
        kpis<<','<<active<<','<<offered<<'\n';
        if (Continue(D("sample_period_s"))) Simulator::Schedule(Seconds(D("sample_period_s")),&Experiment::Sample,this);
    }
    std::vector<E2Metrics> Metrics() const {
        std::vector<E2Metrics> metrics;
        for (const auto& c:cells) {
            double ho=c.ho.size();
            metrics.push_back({std::min(1.,c.used/D("prbs")),ho?std::min(1.,c.pp.size()/ho):0,
                               ho?std::min(1.,c.rlf.size()/ho):0});
        }
        return metrics;
    }
};
} // namespace

int main(int argc,char* argv[]) {
    std::string config,output,mode="disabled";
    CommandLine cmd(__FILE__);
    cmd.AddValue("config","Absolute path to experiment JSON",config);
    cmd.AddValue("output","Output directory",output);
    cmd.AddValue("mode","disabled, prioritize_mro, prioritize_mlb",mode);
    cmd.Parse(argc,argv);
    try {
        if (config.empty() || output.empty()) throw std::invalid_argument("--config and --output are required");
        std::ifstream file(config);
        if (!file) throw std::invalid_argument("Cannot open config file");
        auto cfg=json::parse(file);
        RngSeedManager::SetSeed(cfg.at("seed").get<uint32_t>());
        RngSeedManager::SetRun(cfg.at("rng_run").get<uint64_t>());
        if (cfg.value("control_backend",std::string("internal"))=="e2") {
            // E2SIM owns a detached receiver thread. Keep its callback state alive until process exit.
            auto* experiment=new Experiment(cfg,mode,output);
            experiment->Run();std::cout.flush();std::exit(0);
        }
        Experiment(cfg,mode,output).Run();
        return 0;
    } catch (const std::exception& e) {
        std::cerr<<"CMF experiment failed: "<<e.what()<<'\n';Simulator::Destroy();return 1;
    }
}
