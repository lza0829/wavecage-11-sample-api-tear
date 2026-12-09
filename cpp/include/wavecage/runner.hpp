#pragma once
#include "wavecage/types.hpp"

namespace wavecage {

RunReport run_case(const CaseSpec& spec, double time_limit_ms, bool asan_build);

}  // namespace wavecage
