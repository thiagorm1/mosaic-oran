#pragma once

#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <string>
#include <vector>

namespace orange::cmf {

enum class Mode { Disabled, PrioritizeMro, PrioritizeMlb };

inline Mode ParseMode(const std::string& value) {
    if (value == "disabled") return Mode::Disabled;
    if (value == "prioritize_mro") return Mode::PrioritizeMro;
    if (value == "prioritize_mlb") return Mode::PrioritizeMlb;
    throw std::invalid_argument("Unknown CMF mode: " + value);
}

inline double Ratio(double value) {
    if (!std::isfinite(value) || value < 0) throw std::invalid_argument("Invalid ratio");
    return std::min(value, 1.0);
}

// Upper bounds are inclusive; percentages are those printed in the supplement.
inline double MroTtt(double ratio) {
    ratio = Ratio(ratio);
    const double upper[] = {.2667, .3333, .4, .4667, .5333, .6, .6667, .7333, .8, .8667, .9333, 1};
    const double value[] = {.08, .1, .128, .16, .256, .32, .48, .512, .64, 1.024, 1.28, 2.56};
    for (unsigned i = 0; i < 12; ++i) if (ratio <= upper[i]) return value[i];
    return value[11];
}

inline double MroHysteresis(double ratio) {
    ratio = Ratio(ratio);
    if (ratio <= .15) return 1;
    for (unsigned i = 0; i < 17; ++i) {
        if (ratio <= .20 + .05 * i + 1e-12) return 1.5 + .5 * i;
    }
    return 9.5;
}

inline double MlbCio(double load) {
    load = Ratio(load);
    const double upper[] = {.4545, .5455, .6364, .7273, .8182, .9091, 1};
    for (unsigned i = 0; i < 7; ++i) if (load <= upper[i]) return .5 * i;
    return 3;
}

inline std::string ParameterGroup(const std::string& parameter) {
    if (parameter == "CIO" || parameter == "Hysteresis" || parameter == "TTT" ||
        parameter == "TxPower" || parameter == "ElectricalTilt") return "AffectHandover";
    return {};
}

struct Command {
    std::string source;
    unsigned cell;
    std::string parameter;
    double value;
    double timestamp;
    double duration;
};

struct Decision {
    bool accepted;
    std::string conflict; // none, direct or indirect
    std::string competingSource;
};

// Logical Near-RT RIC CD/CR model. This is not an E2 wire implementation.
class Mitigator {
  public:
    explicit Mitigator(Mode mode) : m_mode(mode) {}

    Decision Evaluate(const Command& command) {
        if (!std::isfinite(command.timestamp) || !std::isfinite(command.value) ||
            !std::isfinite(command.duration) || command.duration <= 0 || command.timestamp < m_lastTime) {
            throw std::invalid_argument("Commands must be finite, chronological and have positive leases");
        }
        m_lastTime = command.timestamp;
        m_active.erase(std::remove_if(m_active.begin(), m_active.end(), [&](const auto& previous) {
            return previous.timestamp + previous.duration <= command.timestamp;
        }), m_active.end());
        Decision result{true, "none", {}};
        if (m_mode != Mode::Disabled) {
            // Detect all matches; direct conflict takes precedence in the audit classification.
            for (const auto& previous : m_active) {
                if (previous.cell != command.cell || previous.source == command.source) continue;
                bool direct = previous.parameter == command.parameter;
                auto group = ParameterGroup(command.parameter);
                bool indirect = !group.empty() && group == ParameterGroup(previous.parameter);
                if (!direct && !indirect) continue;
                if (direct || result.conflict == "none") {
                    result.conflict = direct ? "direct" : "indirect";
                    result.competingSource = previous.source;
                }
                const auto priority = m_mode == Mode::PrioritizeMro ? "MRO" : "MLB";
                if (command.source != priority && previous.source == priority) result.accepted = false;
            }
        }
        if (result.accepted) {
            // Only applied decisions can protect a parameter/group; denied commands cannot.
            m_active.erase(std::remove_if(m_active.begin(), m_active.end(), [&](const auto& previous) {
                return previous.cell == command.cell && previous.parameter == command.parameter;
            }), m_active.end());
            m_active.push_back(command);
        }
        return result;
    }

    std::size_t ActiveCount() const { return m_active.size(); }

  private:
    Mode m_mode;
    double m_lastTime = -1;
    std::vector<Command> m_active;
};

} // namespace orange::cmf
