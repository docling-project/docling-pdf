# SPDX-License-Identifier: MIT
#
# Checks cmake/conformance_fixtures.cmake against a local fake dataset (no network).
# cmake -DBINARY_DIR=<dir> -P tests/c/check_conformance_fixtures.cmake  (works in <dir>/conformance_fixtures)

cmake_minimum_required(VERSION 3.19)

if(NOT BINARY_DIR)
    message(FATAL_ERROR "BINARY_DIR must be set")
endif()
get_filename_component(work "${BINARY_DIR}/conformance_fixtures" ABSOLUTE)
get_filename_component(source_repo "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
if(EXISTS "${work}" AND NOT EXISTS "${work}/.scratch")
    message(FATAL_ERROR "${work} is not a folder of this test")
endif()
file(REMOVE_RECURSE "${work}")
file(WRITE "${work}/.scratch" "")

set(hub "${work}/hub")
if(hub MATCHES "^/")
    set(hub_url "file://${hub}")
else()
    set(hub_url "file:///${hub}")
endif()
string(REPLACE " " "%20" hub_url "${hub_url}")

file(READ "${source_repo}/cmake/conformance_fixtures.cmake" script_text)
string(REPLACE "https://huggingface.co" "${hub_url}" patched_text "${script_text}")
if(patched_text STREQUAL script_text)
    message(FATAL_ERROR "no https://huggingface.co URL found in cmake/conformance_fixtures.cmake")
endif()

set(repo "${work}/repo")
set(script "${repo}/cmake/conformance_fixtures.cmake")
set(fixtures "${repo}/tests/conformance")
set(dataset "docling-project/regression-dataset-for-docling-parse")
file(WRITE "${script}" "${patched_text}")

function(set_pin rev)
    file(WRITE "${repo}/tests/constants.py" "HF_DATASET_REVISION = \"${rev}\"\n")
endfunction()

function(make_revision rev one_content two_content)
    set(resolve_dir "${hub}/datasets/${dataset}/resolve/${rev}/conformance")
    file(WRITE "${resolve_dir}/slice.tsv" "${one_content}")
    file(WRITE "${resolve_dir}/two.txt" "${two_content}")
    file(SHA256 "${resolve_dir}/slice.tsv" one_sha)
    file(SHA256 "${resolve_dir}/two.txt" two_sha)
    file(WRITE "${hub}/api/datasets/${dataset}/tree/${rev}/conformance"
         "[{\"path\": \"conformance/slice.tsv\", \"lfs\": {\"oid\": \"${one_sha}\"}},"
         " {\"path\": \"conformance/two.txt\", \"lfs\": {\"oid\": \"${two_sha}\"}}]\n")
endfunction()

function(run_fetcher case_name expect)
    set(cmd "${CMAKE_COMMAND}")
    set(error_regex "")
    foreach(arg IN LISTS ARGN)
        if(arg STREQUAL "STRICT")
            list(APPEND cmd "-DDPDF_FIXTURES_STRICT=ON")
        else()
            set(error_regex "${arg}")
        endif()
    endforeach()
    list(APPEND cmd -P "${script}")
    execute_process(COMMAND ${cmd} RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
    set(combined "${out}${err}")
    if(expect STREQUAL "OK")
        if(NOT rc EQUAL 0)
            message(FATAL_ERROR "${case_name}: expected success, got ${rc}:\n${combined}")
        endif()
    elseif(expect STREQUAL "FAIL")
        if(rc EQUAL 0)
            message(FATAL_ERROR "${case_name}: expected failure, succeeded:\n${combined}")
        endif()
        if(NOT combined MATCHES "${error_regex}")
            message(FATAL_ERROR "${case_name}: output did not match '${error_regex}':\n${combined}")
        endif()
    else()
        message(FATAL_ERROR "run_fetcher: unknown expectation '${expect}'")
    endif()
endfunction()

function(expect_fixture name expected)
    set(path "${fixtures}/${name}")
    if(NOT EXISTS "${path}")
        message(FATAL_ERROR "missing fixture: ${path}")
    endif()
    file(READ "${path}" actual)
    if(NOT actual STREQUAL expected)
        message(FATAL_ERROR "${name}: expected '${expected}', got '${actual}'")
    endif()
endfunction()

make_revision("aa" "aa-one\n" "aa-two\n")
make_revision("bb" "bb-one\n" "bb-two\n")

# Case 1: interrupted pin change then return.
set_pin("aa")
run_fetcher("fetch aa" OK)
expect_fixture("slice.tsv" "aa-one\n")
expect_fixture("two.txt" "aa-two\n")

file(REMOVE "${hub}/datasets/${dataset}/resolve/bb/conformance/two.txt")
set_pin("bb")
run_fetcher("interrupted update to bb" FAIL "two\\.txt")
expect_fixture("slice.tsv" "bb-one\n")

set_pin("aa")
run_fetcher("return to aa" OK)
expect_fixture("slice.tsv" "aa-one\n")
expect_fixture("two.txt" "aa-two\n")

# Case 2: a complete unpacked tree needs no network. A partial one (no .git, slice.tsv there, the fetch stopped
# before the end) is completed when CMakeLists.txt configures: its own lines run here as a script.
file(RENAME "${hub}" "${hub}.away")
run_fetcher("unpacked offline" OK)
file(RENAME "${hub}.away" "${hub}")

file(READ "${source_repo}/CMakeLists.txt" project_text)
string(FIND "${project_text}" "    # Their inputs, tests/conformance/," block_begin)
string(FIND "${project_text}" "    # The plain-C consumer" block_end)
if(block_begin EQUAL -1 OR NOT block_end GREATER block_begin)
    message(FATAL_ERROR "the conformance fixture lines of CMakeLists.txt moved; update this test")
endif()
math(EXPR block_length "${block_end} - ${block_begin}")
string(SUBSTRING "${project_text}" ${block_begin} ${block_length} block)
file(WRITE "${repo}/configure.cmake" "cmake_minimum_required(VERSION 3.19)\n${block}")
file(REMOVE "${fixtures}/two.txt" "${fixtures}/.hf_revision")
execute_process(COMMAND "${CMAKE_COMMAND}" -P configure.cmake WORKING_DIRECTORY "${repo}"
                RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE out)
if(NOT rc EQUAL 0)
    message(FATAL_ERROR "configuring the partial tree failed:\n${out}")
endif()
expect_fixture("slice.tsv" "aa-one\n")
expect_fixture("two.txt" "aa-two\n")

# Case 3: edited fixture stays in a normal run and fails in a strict run.
file(WRITE "${fixtures}/slice.tsv" "local edit\n")
run_fetcher("edited fixture normal" OK)
expect_fixture("slice.tsv" "local edit\n")
run_fetcher("edited fixture strict" FAIL "slice\\.tsv differs" STRICT)

expect_fixture("slice.tsv" "local edit\n")
run_fetcher("normal run after a strict one" OK)
expect_fixture("slice.tsv" "local edit\n")

# Case 4: a refused listing (here a second entry without a SHA-256) keeps the saved listing and the edit.
file(SHA256 "${hub}/datasets/${dataset}/resolve/bb/conformance/slice.tsv" one_sha)
file(WRITE "${hub}/api/datasets/${dataset}/tree/bb/conformance"
     "[{\"path\": \"conformance/slice.tsv\", \"lfs\": {\"oid\": \"${one_sha}\"}},"
     " {\"path\": \"conformance/two.txt\", \"lfs\": {\"oid\": \"bad\"}}]\n")
file(SHA256 "${fixtures}/.listing.json" listing_sha)
set_pin("bb")
run_fetcher("refused listing" FAIL "lfs\\.oid")
expect_fixture(".hf_revision" "aa")
file(SHA256 "${fixtures}/.listing.json" listing_sha_after)
if(NOT listing_sha_after STREQUAL listing_sha)
    message(FATAL_ERROR "a refused listing replaced .listing.json")
endif()
set_pin("aa")
run_fetcher("return after a refused listing" OK)
expect_fixture("slice.tsv" "local edit\n")

# Case 5: a listing of another revision beside the pin's .hf_revision (an older script could leave that) does not
# get into a release.
file(REMOVE "${fixtures}/slice.tsv" "${fixtures}/two.txt")
file(WRITE "${fixtures}/slice.tsv" "bb-one\n")
file(WRITE "${fixtures}/two.txt" "aa-two\n")
file(WRITE "${fixtures}/.listing.json"
     "[{\"path\": \"conformance/slice.tsv\", \"lfs\": {\"oid\": \"${one_sha}\"}}]\n")
run_fetcher("strict run with another listing" FAIL "slice\\.tsv differs" STRICT)
