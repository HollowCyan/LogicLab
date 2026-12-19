add_executable(test_core_smoke test_core_smoke.cpp)
target_link_libraries(test_core_smoke PRIVATE logiclab_core)

# Make the shared library discoverable when ctest runs the binary from the build tree.
if(WIN32)
    add_custom_command(TARGET test_core_smoke POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            $<TARGET_FILE:logiclab_core> $<TARGET_FILE_DIR:test_core_smoke>
    )
endif()

add_test(NAME core_smoke COMMAND test_core_smoke)
