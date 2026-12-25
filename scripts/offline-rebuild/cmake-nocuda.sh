#!/bin/bash
# cmake front for the offline build (2.INIX-113): CMake searches /opt/cuda and /usr/local/cuda for nvcc on its own, and
# the OSXCross LLVM configure (clang/CMakeLists.txt find_package(CUDA)) then runs nvcc and nvidia-modprobe from the host. Disabling the package ends that probe.
# Configure runs only; `cmake -E`, `--build` and friends pass through. cmake-real is the pinned host cmake.
real=$(dirname "$0")/cmake-real
case "${1:-}" in -E|--build|--install|--version|--help|--open|-P) exec "$real" "$@";; esac
exec "$real" -DCMAKE_DISABLE_FIND_PACKAGE_CUDA=ON -DCMAKE_DISABLE_FIND_PACKAGE_CUDAToolkit=ON -DCMAKE_CUDA_COMPILER=NOTFOUND "$@"
