# CMakeLists.txt - LogicLab modern cross-platform build system
cmake_minimum_required(VERSION 3.20)
project(LogicLab VERSION 4.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# ---- Options ----
option(LOGICLAB_BUILD_TESTS "Build C++ unit tests" ON)
option(LOGICLAB_BUILD_PYTHON "Build Python wheel bindings" ON)
option(LOGICLAB_ENABLE_SIMD "Enable SIMD optimizations" ON)
option(LOGICLAB_ENABLE_LTO "Enable link-time optimization" OFF)

# ---- Compiler flags ----
if(MSVC)
    add_compile_options(/W4 /permissive- /Zc:__cplusplus)
    if(LOGICLAB_ENABLE_SIMD)
        add_compile_options(/arch:AVX2)
    endif()
else()
    add_compile_options(-Wall -Wextra -Wpedantic -Werror=return-type)
    if(LOGICLAB_ENABLE_SIMD)
        add_compile_options(-mavx2 -mfma -msse4.2)
    endif()
endif()

if(LOGICLAB_ENABLE_LTO)
    include(CheckIPOSupported)
    check_ipo_supported(RESULT ipo_supported)
    if(ipo_supported)
        set(CMAKE_INTERPROCEDURAL_OPTIMIZATION ON)
    endif()
endif()

# ---- Core library ----
add_library(logiclab_core SHARED core/dllmain.cpp)
target_include_directories(logiclab_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/core)
set_target_properties(logiclab_core PROPERTIES
    OUTPUT_NAME "logiclab_core"
    PREFIX ""
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN ON
)
if(WIN32)
    target_compile_definitions(logiclab_core PRIVATE LOGICLAB_CORE_EXPORTS)
endif()

# ---- Tests (GoogleTest) ----
if(LOGICLAB_BUILD_TESTS)
    enable_testing()
    find_package(GTest CONFIG QUIET)
    if(NOT GTest_FOUND)
        include(FetchContent)
        FetchContent_Declare(googletest
            URL https://github.com/google/googletest/archive/refs/tags/v1.14.0.zip
        )
        set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
        FetchContent_MakeAvailable(googletest)
    endif()
    add_subdirectory(tests/cpp)
endif()

# ---- Python package ----
if(LOGICLAB_BUILD_PYTHON)
    find_package(Python3 COMPONENTS Interpreter Development REQUIRED)
    # Use scikit-build or just install via pip editable
    install(TARGETS logiclab_core LIBRARY DESTINATION logiclab/_internal)
endif()

# ---- Install ----
install(TARGETS logiclab_core
    RUNTIME DESTINATION bin
    LIBRARY DESTINATION lib
    ARCHIVE DESTINATION lib
)
install(FILES core/logiclab_core.h DESTINATION include)

# ---- Summary ----
message(STATUS "LogicLab ${PROJECT_VERSION}")
message(STATUS "  Build tests: ${LOGICLAB_BUILD_TESTS}")
message(STATUS "  SIMD: ${LOGICLAB_ENABLE_SIMD}")
message(STATUS "  LTO: ${LOGICLAB_ENABLE_LTO}")
