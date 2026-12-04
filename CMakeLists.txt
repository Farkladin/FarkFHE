cmake_minimum_required(VERSION 3.20)
project(FarkFHE VERSION 0.1.0 LANGUAGES CXX)

add_library(farkfhe_placement
  FarkFHE/Placement/PlacementGraph.cpp
  FarkFHE/Placement/LevelEvaluator.cpp
  FarkFHE/Placement/PlacementState.cpp
  FarkFHE/Placement/PlacementOptimizer.cpp
  FarkFHE/Placement/C0Instance.cpp
  FarkFHE/Placement/BootstrapCostModel.cpp
  FarkFHE/Placement/WeightedPlacementOptimizer.cpp
  FarkFHE/Placement/C1Instance.cpp
  FarkFHE/Placement/LevelScalePlacement.cpp
  FarkFHE/Placement/EjectionSearch.cpp
  FarkFHE/Placement/LevelRequirements.cpp
  FarkFHE/Placement/LevelDomainSearch.cpp
)
target_include_directories(farkfhe_placement PUBLIC FarkFHE)
target_compile_features(farkfhe_placement PUBLIC cxx_std_20)
set_target_properties(farkfhe_placement PROPERTIES CXX_EXTENSIONS OFF)
if(CMAKE_CXX_COMPILER_ID MATCHES "Clang|GNU")
  target_compile_options(farkfhe_placement PRIVATE -Wall -Wextra -Wpedantic -Wconversion)
endif()

add_executable(FarkFHE FarkFHE/main.cpp)
target_link_libraries(FarkFHE PRIVATE farkfhe_placement)

add_executable(farkfhe-c0 tools/c0_engine.cpp)
target_link_libraries(farkfhe-c0 PRIVATE farkfhe_placement)

add_executable(farkfhe-c1 tools/c1_engine.cpp)
target_link_libraries(farkfhe-c1 PRIVATE farkfhe_placement)

add_executable(farkfhe-c2 tools/c2_engine.cpp)
target_link_libraries(farkfhe-c2 PRIVATE farkfhe_placement)

include(CTest)
if(BUILD_TESTING)
  add_executable(placement_tests tests/PlacementTests.cpp)
  target_link_libraries(placement_tests PRIVATE farkfhe_placement)
  add_test(NAME placement_tests COMMAND placement_tests)
  add_executable(level_scale_tests tests/LevelScaleTests.cpp)
  target_link_libraries(level_scale_tests PRIVATE farkfhe_placement)
  add_test(NAME level_scale_tests COMMAND level_scale_tests)
  add_executable(level_scale_state_tests tests/LevelScaleStateTests.cpp)
  target_link_libraries(level_scale_state_tests PRIVATE farkfhe_placement)
  add_test(NAME level_scale_state_tests COMMAND level_scale_state_tests)
  add_executable(ejection_tests tests/EjectionTests.cpp)
  target_link_libraries(ejection_tests PRIVATE farkfhe_placement)
  add_test(NAME ejection_tests COMMAND ejection_tests)
  add_executable(domain_tests tests/DomainTests.cpp)
  target_link_libraries(domain_tests PRIVATE farkfhe_placement)
  add_test(NAME domain_tests COMMAND domain_tests)
  add_executable(joint_domain_tests tests/JointDomainTests.cpp)
  target_link_libraries(joint_domain_tests PRIVATE farkfhe_placement)
  add_test(NAME joint_domain_tests COMMAND joint_domain_tests)
  option(FARKFHE_ENABLE_ILP_TESTS "Run optional SciPy/HiGHS reference tests" ON)
  if(FARKFHE_ENABLE_ILP_TESTS)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
      execute_process(COMMAND "${Python3_EXECUTABLE}" -c "from scipy.optimize import milp"
        RESULT_VARIABLE FARKFHE_SCIPY_STATUS OUTPUT_QUIET ERROR_QUIET)
      if(FARKFHE_SCIPY_STATUS EQUAL 0)
        add_test(NAME c0_ilp_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c0_reference.py"
            --engine $<TARGET_FILE:farkfhe-c0> --verbose)
        add_test(NAME c1_ilp_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c1_reference.py"
            --engine $<TARGET_FILE:farkfhe-c1> --c0-engine $<TARGET_FILE:farkfhe-c0> --verbose)
        add_test(NAME c2_ilp_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c2_reference.py"
            --engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME local_subproblem_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_local_search_audit.py"
            --c0-engine $<TARGET_FILE:farkfhe-c0> --c1-engine $<TARGET_FILE:farkfhe-c1>
            --c2-engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME c2_local_domain_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c2_domains.py"
            --engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME c2_resident_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c2_resident.py"
            --engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME c2_path_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c2_paths.py"
            --engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME c2_region_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c2_regions.py"
            --engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME c2_chain_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c2_chains.py"
            --engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME c3_empirical_reference
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c3_reference.py"
            --engine $<TARGET_FILE:farkfhe-c2> --verbose)
        add_test(NAME c3_large_import
          COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_c3_large_import.py" --verbose)
      else()
        message(STATUS "C0 ILP tests unavailable: ${Python3_EXECUTABLE} lacks scipy.optimize.milp")
      endif()
    else()
      message(STATUS "C0 ILP tests unavailable: Python3 interpreter not found")
    endif()
  endif()
endif()
