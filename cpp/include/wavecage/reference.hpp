#pragma once
#include "wavecage/grid.hpp"
#include <utility>

namespace wavecage {

void fill_reference(const CaseSpec& spec, double t, std::vector<double>& out);
std::pair<double, double> error_vs_reference(const Grid& g, const CaseSpec& spec, double t);

}  // namespace wavecage
