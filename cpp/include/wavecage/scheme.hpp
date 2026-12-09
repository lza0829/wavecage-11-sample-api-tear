#pragma once
#include "wavecage/grid.hpp"

namespace wavecage {

// Classic leapfrog / centered second difference for u_tt = c^2 u_xx
void leapfrog_step(Grid& g, double c, double dt);

void init_pluck(Grid& g, double amp);
void init_sine(Grid& g, double amp, double mode);

}  // namespace wavecage
