cmake_minimum_required(VERSION 3.16)
project(wavecage LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

option(WAVECAGE_ASAN "Build with AddressSanitizer" OFF)

add_library(wavecage_core
  src/grid.cpp
  src/scheme.cpp
  src/cfl.cpp
  src/energy.cpp
  src/reference.cpp
  src/casebook.cpp
  src/runner.cpp
)
target_include_directories(wavecage_core PUBLIC include)
target_compile_options(wavecage_core PRIVATE -Wall -Wextra -O1)

if(WAVECAGE_ASAN)
  target_compile_options(wavecage_core PUBLIC -fsanitize=address -fno-omit-frame-pointer)
  target_link_options(wavecage_core PUBLIC -fsanitize=address -fno-omit-frame-pointer)
endif()

add_executable(wavecage_run apps/run_case.cpp)
target_link_libraries(wavecage_run PRIVATE wavecage_core)
if(WAVECAGE_ASAN)
  target_compile_definitions(wavecage_run PRIVATE WAVECAGE_ASAN_BUILD=1)
endif()

enable_testing()
add_test(NAME smoke_pluck COMMAND wavecage_run --case pluck_safe --format kv)
add_test(NAME smoke_sine COMMAND wavecage_run --case sine_safe --format kv)
