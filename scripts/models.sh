set -eu
mkdir -p models
base=${MODEL_URL:-https://huggingface.co/unsloth/Qwen3-4B-GGUF/resolve/22c9fc8a8c7700b76a1789366280a6a5a1ad1120}
for q in Q4_K_M Q8_0; do
    file=Qwen3-4B-$q.gguf
    if ! grep -F "$file" models.sha256 | sha256sum --status -c; then
        curl -fLsS --retry 5 -C - "$base/$file" -o "models/$file.part"
        mv "models/$file.part" "models/$file"
    fi
done
sha256sum -c models.sha256
