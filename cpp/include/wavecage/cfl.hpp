#pragma once
#include "wavecage/types.hpp"

namespace wavecage {

double compute_cfl(double c, double dt, double dx);
GateResult check_cfl(double cfl, double limit, bool ignore_gate);

}  // namespace wavecage
