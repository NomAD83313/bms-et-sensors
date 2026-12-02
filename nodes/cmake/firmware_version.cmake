# Derives the Matter firmware version for a node project. Include before project().
#
# Matter OTA only offers an image whose SoftwareVersion (u32) is greater than the
# running one, so the number must grow with every change:
#   PROJECT_VER_NUMBER = 0xE0000000 + seconds since 2026-01-01 UTC of
#     - the HEAD commit time for a clean nodes/ tree, or
#     - the newest modification time of an uncommitted file under nodes/
#       (at least HEAD commit time + 1 s), so rebuilding unchanged sources
#       keeps the same number.
#   PROJECT_VER / MATTER_NODE_GIT_COMMIT = <12-char HEAD hash>[-dirty]
# The base stays above the older hash-derived numbers (< 0xE0000000 in the lab)
# and leaves room until 2043.
#
# Overrides: -DMATTER_NODE_FIRMWARE_VERSION=<string>
#            -DMATTER_NODE_SOFTWARE_VERSION_U32=<hex without 0x>

set(BMS_FW_NODES_DIR "${CMAKE_CURRENT_LIST_DIR}/..")
set(BMS_FW_VERSION_EPOCH 1767225600)   # 2026-01-01T00:00:00Z
set(BMS_FW_VERSION_BASE 0xE0000000)
set(BMS_FW_VERSION_SPAN 536870911)   # 0x1FFFFFFF

function(bms_fw_git out_var)
    execute_process(
        COMMAND git ${ARGN}
        WORKING_DIRECTORY "${BMS_FW_NODES_DIR}"
        OUTPUT_VARIABLE output
        OUTPUT_STRIP_TRAILING_WHITESPACE
        ERROR_QUIET
        RESULT_VARIABLE result
    )
    if(NOT result EQUAL 0)
        set(output "")
    endif()
    set(${out_var} "${output}" PARENT_SCOPE)
endfunction()

bms_fw_git(_bms_fw_hash rev-parse --short=12 HEAD)
bms_fw_git(_bms_fw_commit_time log -1 --format=%ct HEAD)
bms_fw_git(_bms_fw_toplevel rev-parse --show-toplevel)
bms_fw_git(_bms_fw_status status --porcelain --untracked-files=all -- .)
string(TIMESTAMP _bms_fw_now "%s" UTC)

if(_bms_fw_hash STREQUAL "" OR _bms_fw_commit_time STREQUAL "")
    set(MATTER_NODE_GIT_COMMIT "unknown")
    set(_bms_fw_time "${_bms_fw_now}")
else()
    set(MATTER_NODE_GIT_COMMIT "${_bms_fw_hash}")
    set(_bms_fw_time "${_bms_fw_commit_time}")
    if(NOT _bms_fw_status STREQUAL "")
        string(APPEND MATTER_NODE_GIT_COMMIT "-dirty")
        math(EXPR _bms_fw_time "${_bms_fw_commit_time} + 1")
        string(REPLACE "\n" ";" _bms_fw_lines "${_bms_fw_status}")
        foreach(_bms_fw_line IN LISTS _bms_fw_lines)
            # Porcelain v1: "XY path" or "XY old -> new"; paths are relative to the repo root.
            # REGEX REPLACE re-applies "^" after each match, so cut the status columns by position.
            string(SUBSTRING "${_bms_fw_line}" 3 -1 _bms_fw_path)
            string(FIND "${_bms_fw_path}" " -> " _bms_fw_arrow)
            if(_bms_fw_arrow GREATER -1)
                math(EXPR _bms_fw_arrow "${_bms_fw_arrow} + 4")
                string(SUBSTRING "${_bms_fw_path}" ${_bms_fw_arrow} -1 _bms_fw_path)
            endif()
            if(_bms_fw_path MATCHES "^\"(.*)\"$")
                set(_bms_fw_path "${CMAKE_MATCH_1}")
            endif()
            set(_bms_fw_abs "${_bms_fw_toplevel}/${_bms_fw_path}")
            if(EXISTS "${_bms_fw_abs}" AND NOT IS_DIRECTORY "${_bms_fw_abs}")
                file(TIMESTAMP "${_bms_fw_abs}" _bms_fw_mtime "%s" UTC)
                if(_bms_fw_mtime GREATER _bms_fw_time)
                    set(_bms_fw_time "${_bms_fw_mtime}")
                endif()
            endif()
        endforeach()
    endif()
endif()

if(DEFINED MATTER_NODE_FIRMWARE_VERSION)
    set(MATTER_NODE_GIT_COMMIT "${MATTER_NODE_FIRMWARE_VERSION}")
endif()

if(DEFINED MATTER_NODE_SOFTWARE_VERSION_U32)
    math(EXPR PROJECT_VER_NUMBER "0x${MATTER_NODE_SOFTWARE_VERSION_U32}" OUTPUT_FORMAT DECIMAL)
else()
    math(EXPR _bms_fw_offset "${_bms_fw_time} - ${BMS_FW_VERSION_EPOCH}")
    if(_bms_fw_offset LESS 0 OR _bms_fw_offset GREATER ${BMS_FW_VERSION_SPAN})
        message(FATAL_ERROR "Firmware version time ${_bms_fw_time} is outside the supported range.")
    endif()
    math(EXPR PROJECT_VER_NUMBER "${BMS_FW_VERSION_BASE} + ${_bms_fw_offset}" OUTPUT_FORMAT DECIMAL)
endif()
set(PROJECT_VER "${MATTER_NODE_GIT_COMMIT}")
math(EXPR _bms_fw_hex "${PROJECT_VER_NUMBER}" OUTPUT_FORMAT HEXADECIMAL)
message(STATUS "Matter firmware version: ${PROJECT_VER} (${PROJECT_VER_NUMBER}, ${_bms_fw_hex})")

# Re-run configure when HEAD moves or a tracked node source changes, so the
# version never lags behind the code being built.
bms_fw_git(_bms_fw_head_path rev-parse --path-format=absolute --git-path HEAD)
bms_fw_git(_bms_fw_ref symbolic-ref -q HEAD)
set(_bms_fw_depends "${_bms_fw_head_path}")
if(NOT _bms_fw_ref STREQUAL "")
    bms_fw_git(_bms_fw_ref_path rev-parse --path-format=absolute --git-path "${_bms_fw_ref}")
    bms_fw_git(_bms_fw_packed_path rev-parse --path-format=absolute --git-path packed-refs)
    list(APPEND _bms_fw_depends "${_bms_fw_ref_path}" "${_bms_fw_packed_path}")
endif()
bms_fw_git(_bms_fw_tracked ls-files --full-name -- .)
string(REPLACE "\n" ";" _bms_fw_tracked "${_bms_fw_tracked}")
foreach(_bms_fw_path IN LISTS _bms_fw_tracked)
    if(NOT _bms_fw_path MATCHES "\\.(md|png)$")
        list(APPEND _bms_fw_depends "${_bms_fw_toplevel}/${_bms_fw_path}")
    endif()
endforeach()
foreach(_bms_fw_dep IN LISTS _bms_fw_depends)
    if(EXISTS "${_bms_fw_dep}")
        set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_bms_fw_dep}")
    endif()
endforeach()
