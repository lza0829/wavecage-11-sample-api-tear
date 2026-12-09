#pragma once
#include "wavecage/grid.hpp"

namespace wavecage {

double discrete_energy(const Grid& g, double c, double dt);
GateResult check_energy_drift(double e0, double e1, double limit);

}  // namespace wavecage
