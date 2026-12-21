#!/bin/sh
set -eu
# Build portable and AVX2 CPU kernels. The loader selects at runtime.
sed -i -E '/ggml_add_cpu_backend_variant\(/ { /variant\((x64|haswell|sandybridge)[ )]/!d; }' ggml/src/CMakeLists.txt
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_STANDARD=20 -DCMAKE_CXX_STANDARD_REQUIRED=ON \
    -DGGML_NATIVE=OFF -DGGML_CPU_ALL_VARIANTS=ON -DGGML_BACKEND_DL=ON -DGGML_CUDA=OFF \
    -DLLAMA_BUILD_KITTEN_TTS=ON -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_TESTS=OFF \
    -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_CURL=OFF \
    -DCMAKE_PREFIX_PATH="$(python -c 'import torch; print(torch.utils.cmake_prefix_path)')"
cmake --build build --target kitten-tts --parallel "${BUILD_JOBS:-2}"
mkdir -p "$1"
cp -L build/bin/kitten-tts build/bin/*.so* "$1/"
cp -r build/tools/kitten-tts/text-processing/data "$1/"
