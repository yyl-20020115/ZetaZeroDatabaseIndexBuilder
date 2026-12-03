cmake_minimum_required(VERSION 3.16)

project(platt_zeros LANGUAGES C CXX)

set(CMAKE_C_STANDARD 99)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(SQLITE_DIR "${CMAKE_CURRENT_SOURCE_DIR}" CACHE PATH
    "Directory containing sqlite3.c and sqlite3.h")
set(DATA_DIR "../" CACHE PATH
    "Directory containing the zero data files")
set(INDEX_DB "${DATA_DIR}/index.db" CACHE FILEPATH
    "Path for the generated index database")

if(NOT EXISTS "${SQLITE_DIR}/sqlite3.c" OR
   NOT EXISTS "${SQLITE_DIR}/sqlite3.h")
    message(FATAL_ERROR
        "SQLITE_DIR must contain sqlite3.c and sqlite3.h: ${SQLITE_DIR}")
endif()

find_package(Threads REQUIRED)

add_library(sqlite3 STATIC "${SQLITE_DIR}/sqlite3.c")
target_include_directories(sqlite3 PUBLIC "${SQLITE_DIR}")
target_link_libraries(sqlite3 PUBLIC Threads::Threads ${CMAKE_DL_LIBS})

add_executable(build_index build_index.cc)
target_link_libraries(build_index PRIVATE sqlite3)

if(UNIX)
    target_link_libraries(build_index PRIVATE m)
endif()

add_custom_target(run-index
    COMMAND $<TARGET_FILE:build_index> "${DATA_DIR}" "${INDEX_DB}"
    DEPENDS build_index
    WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
    COMMENT "Building the zero index"
    VERBATIM
)

find_package(Python3 COMPONENTS Interpreter QUIET)
if(Python3_Interpreter_FOUND AND
   EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/print_every_million.py")
    add_custom_target(print-millions
        COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/print_every_million.py"
        WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
        COMMENT "Printing every millionth zero"
        VERBATIM
    )
endif()