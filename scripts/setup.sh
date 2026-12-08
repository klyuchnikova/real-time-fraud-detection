set -eu
mkdir -p .engine
cd .engine
for prefix in '' cudart-; do
    file=${prefix}llama-b13077-bin-ubuntu-cuda-12.8-x64.tar.gz
    if grep -F "  $file" ../engine.sha256 | sha256sum --status -c; then
        continue
    fi
    curl -fsSL --retry 5 -C - "https://github.com/ggml-org/llama.cpp/releases/download/b13077/$file" -o "$file"
done
sha256sum -c ../engine.sha256
for archive in *b13077-bin-ubuntu-cuda-12.8-x64.tar.gz; do
    tar xzf "$archive"
done
