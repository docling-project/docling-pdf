# SPDX-License-Identifier: MIT
#
# The bundled OpenJPEG and lcms2 are built with optimization. A compiler keeps a small static inline helper as a
# symbol of its own only without optimization. If an update of a pin renames a helper, choose another one here.
# cmake -DNM=<nm> -DLIBRARY=<static library> -DFUNCTION=<public function> -DHELPER=<inline helper>
#       -P check_optimized.cmake

cmake_minimum_required(VERSION 3.12)

if(NOT NM)
    message(FATAL_ERROR "NM is not set; pass -DNM=<nm>")
endif()

execute_process(COMMAND "${NM}" "${LIBRARY}" OUTPUT_VARIABLE listing RESULT_VARIABLE result ERROR_QUIET)
if(NOT result EQUAL 0)
    message(FATAL_ERROR "${NM} failed on ${LIBRARY}")
endif()
# Mach-O prepends an underscore. The public function shows that the listing is complete.
if(NOT listing MATCHES " T _?${FUNCTION}\r?\n")
    message(FATAL_ERROR "${FUNCTION} is not in ${LIBRARY}")
endif()
if(listing MATCHES " t _?${HELPER}\r?\n")
    message(FATAL_ERROR "${LIBRARY} is built without optimization: ${HELPER} is not inlined")
endif()
message(STATUS "${LIBRARY} is optimized")
