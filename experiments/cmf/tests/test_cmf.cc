#include "../include/cmf.hpp"
#include <cassert>
#include <iostream>
#include <limits>

using namespace orange::cmf;

int main() {
    assert(MroTtt(0) == .08);
    assert(MroTtt(.2667) == .08);
    assert(MroTtt(.26671) == .1);
    assert(MroTtt(.95) == 2.56);
    assert(MroHysteresis(.15) == 1);
    assert(MroHysteresis(.1501) == 1.5);
    assert(MroHysteresis(1) == 9.5);
    assert(MlbCio(.4545) == 0);
    assert(MlbCio(.45451) == .5);
    assert(MlbCio(1) == 3);

    Mitigator cmf(Mode::PrioritizeMro);
    assert(cmf.Evaluate({"MRO", 1, "TTT", .128, 0, 1}).accepted);
    auto indirect = cmf.Evaluate({"MLB", 1, "CIO", 2, .1, 1});
    assert(!indirect.accepted && indirect.conflict == "indirect");
    assert(cmf.ActiveCount() == 1); // A rejected command is not active.
    auto direct = cmf.Evaluate({"MLB", 1, "TTT", .064, .2, 1});
    assert(!direct.accepted && direct.conflict == "direct");
    assert(cmf.Evaluate({"MLB", 2, "CIO", 2, .3, 1}).accepted); // Different cell.
    assert(cmf.Evaluate({"MRO", 1, "Hysteresis", 2, .4, .5}).accepted); // Same xApp.
    assert(cmf.Evaluate({"MLB", 1, "CIO", 2, 1, 1}).accepted); // Lease expiry boundary.

    Mitigator mlb(Mode::PrioritizeMlb);
    assert(mlb.Evaluate({"MLB", 1, "CIO", 2, 0, 1}).accepted);
    assert(!mlb.Evaluate({"MRO", 1, "TTT", .128, .1, 1}).accepted);
    assert(mlb.Evaluate({"MRO", 1, "Other", 1, .2, 1}).accepted);

    Mitigator off(Mode::Disabled);
    assert(off.Evaluate({"MRO", 1, "TTT", .128, 0, 1}).accepted);
    assert(off.Evaluate({"MLB", 1, "CIO", 2, .1, 1}).accepted);
    bool invalid = false;
    try { ParseMode("wrong"); } catch (const std::invalid_argument&) { invalid = true; }
    assert(invalid);
    invalid = false;
    try { MroTtt(std::numeric_limits<double>::quiet_NaN()); }
    catch (const std::invalid_argument&) { invalid = true; }
    assert(invalid);
    std::cout << "CMF: mapping, DCD, ICD, priorities, targets and lease expiry passed\n";
}
