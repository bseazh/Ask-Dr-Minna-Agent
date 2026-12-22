#!/usr/bin/env bash
# Generate the Python pb2 stubs into inference/generated/ (git-ignored) and
# normalize the imports to the `inference.generated` package style. This is
# the single source of truth for that flow: local dev and CI (workflow
# inference job) both call it; deploy_tencent_full.sh runs the same steps
# remotely. The Go stubs (server/internal/pb) still need protoc 29.3 via
# scripts/generate_proto.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python}
"$PY" -m grpc_tools.protoc --proto_path=proto \
  --python_out=inference/generated --grpc_python_out=inference/generated \
  proto/*.proto

mkdir -p inference/generated
touch inference/generated/__init__.py

# Cross-stub imports are generated as bare `import common_pb2`; rewrite them
# to the package style (same sed as deploy_tencent_full.sh).
for f in inference/generated/*_pb2.py inference/generated/*_pb2_grpc.py; do
  sed -i.bak 's/^import \([a-z_]*\)_pb2/from inference.generated import \1_pb2/' "$f"
  rm -f "$f.bak"
done

# Smoke: import every generated stub so a broken normalization fails HERE,
# with a clear message, instead of surfacing as a pytest collection error.
"$PY" - <<'PY'
import importlib

for mod in ("common_pb2", "asr_pb2", "asr_pb2_grpc", "avatar_pb2", "avatar_pb2_grpc",
            "llm_pb2", "llm_pb2_grpc", "tts_pb2", "tts_pb2_grpc",
            "voice_llm_pb2", "voice_llm_pb2_grpc"):
    importlib.import_module(f"inference.generated.{mod}")
print("pb2 OK: all generated stubs import cleanly")
PY
