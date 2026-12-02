add_executable(orange-cmf orange-cmf.cc)
find_library(ORANGE_E2SIM_LIBRARY NAMES e2sim REQUIRED)
# Track the local static archive so the O-RAN shared module is relinked after its update.
target_link_libraries(${liboran-interface} PRIVATE "${ORANGE_E2SIM_LIBRARY}")
target_link_libraries(orange-cmf PRIVATE ${libcore} ${libnetwork} ${libmobility} ${libpropagation} ${liboran-interface})
target_compile_features(orange-cmf PRIVATE cxx_std_17)
set_target_properties(orange-cmf PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_OUTPUT_DIRECTORY}/scratch/orange-cmf")
