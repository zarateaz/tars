#!/usr/bin/env bash
# J.E.A.R.V.I.S. sin internet: whisper.cpp (oír) + llama.cpp (pensar) + Piper (hablar).
# Sin sudo: todo queda en ~/.local/share/jearvis. Se puede repetir: salta lo ya hecho.
set -euo pipefail
BASE="${JEARVIS_LOCAL_HOME:-$HOME/.local/share/jearvis}"
JOBS="${JEARVIS_JOBS:-4}"          # 4 hilos: compilar con 12 agota una laptop de 8 GB
WHISPER_TAG=v1.9.6
LLAMA_TAG=v1.2.0
mkdir -p "$BASE"/{bin,models,src,logs}

# Descarga de Hugging Face comprobando el SHA-256 que publica el propio repositorio
hf() { # repo ruta destino
  local repo=$1 file=$2 out="$BASE/models/$3" want dir
  [ -f "$out.ok" ] && { echo "ya está: $3"; return 0; }
  dir=$(dirname "$file"); [ "$dir" = . ] && dir="" || dir="/$dir"
  want=$(curl -fsS --retry 3 -m 30 "https://huggingface.co/api/models/$repo/tree/main$dir" \
        | jq -er --arg f "$file" '.[]|select(.path==$f)|.lfs.oid')
  curl -fSs --retry 5 --retry-all-errors -C - -L -o "$out.part" "https://huggingface.co/$repo/resolve/main/$file"
  echo "$want  $out.part" | sha256sum -c --quiet
  mv "$out.part" "$out"; touch "$out.ok"; echo "verificado: $3"
}

build() { # nombre repo tag objetivo
  local name=$1 repo=$2 tag=$3 target=$4 src="$BASE/src/$1"
  [ -x "$BASE/bin/$target" ] && [ "$(cat "$BASE/bin/$target.tag" 2>/dev/null)" = "$tag" ] && { echo "ya está: $target"; return 0; }
  [ -d "$src/.git" ] || git clone -q --depth 1 --branch "$tag" "https://github.com/$repo" "$src"
  cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF >"$BASE/logs/$name.log" 2>&1
  nice -n 10 cmake --build "$src/build" --target "$target" -j "$JOBS" >>"$BASE/logs/$name.log" 2>&1
  install -m755 "$src/build/bin/$target" "$BASE/bin/$target"; echo "$tag" >"$BASE/bin/$target.tag"
  echo "compilado: $target"
}

pids=()
hf ggerganov/whisper.cpp ggml-small-q5_1.bin whisper-small.bin & pids+=($!)
hf Qwen/Qwen2.5-3B-Instruct-GGUF qwen2.5-3b-instruct-q4_k_m.gguf llm.gguf & pids+=($!)
hf rhasspy/piper-voices es/es_MX/ald/medium/es_MX-ald-medium.onnx voz.onnx & pids+=($!)
( curl -fsSL --retry 3 -o "$BASE/models/voz.onnx.json" \
    https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_MX/ald/medium/es_MX-ald-medium.onnx.json
  [ -x "$BASE/venv/bin/python" ] || uv venv -q --python 3.12 "$BASE/venv"
  uv pip install -q --python "$BASE/venv/bin/python" piper-tts==1.9.2 numpy pypdf && echo "listo: venv" ) & pids+=($!)
# Las dos compilaciones van una tras otra para no llenar la RAM
( set -e; build whisper ggml-org/whisper.cpp "$WHISPER_TAG" whisper-server
  build llama ggml-org/llama.cpp "$LLAMA_TAG" llama-server ) & pids+=($!)
fail=0; for p in "${pids[@]}"; do wait "$p" || fail=1; done
[ $fail = 0 ] && echo "INSTALACIÓN COMPLETA" || { echo "FALLÓ algún paso (ver $BASE/logs)"; exit 1; }
