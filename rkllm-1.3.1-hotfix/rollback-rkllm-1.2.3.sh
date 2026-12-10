#!/bin/bash
# Restore the RKLLM 1.2.3 runtime and 1.2.3 ctypes bindings.
set -e

[ "$(id -u)" = "0" ] || { echo "run as root" >&2; exit 1; }
cd "$(dirname "$0")"

K=/opt/AiModel/rkllm
S=$K/server
PAIRS=(
  "$S/lib/librkllmrt.so"
  "$K/librkllmrt.so"
  "$S/flask_server.py"
  "$S/gradio_server.py"
  "$K/rkllm_probe.py"
)

WAS_RKLLM=0; WAS_OPENAI=0
systemctl is-active --quiet rkllm && WAS_RKLLM=1 || true
systemctl is-active --quiet rkllm-openai && WAS_OPENAI=1 || true
if [ "$WAS_RKLLM" = 1 ] || [ "$WAS_OPENAI" = 1 ]; then
  systemctl stop rkllm-openai rkllm 2>/dev/null || true
fi

for f in "${PAIRS[@]}"; do
  if [ ! -f "$f.1.2.3.bak" ]; then
    echo "missing backup: $f.1.2.3.bak" >&2
    exit 1
  fi
done

for f in "${PAIRS[@]}"; do
  cat "$f.1.2.3.bak" > "$f"
  echo "restored $f"
done

printf '1.2.3\n' > "$K/RKLLM-RUNTIME-VERSION"
python3 - "$S/flask_server.py" "$S/gradio_server.py" "$K/rkllm_probe.py" <<'PY'
import py_compile, sys
for p in sys.argv[1:]:
    py_compile.compile(p, cfile='/tmp/_rkllm_123_chk.pyc', doraise=True)
    print('OK', p)
PY
md5sum "$S/lib/librkllmrt.so" "$K/librkllmrt.so" "$S/flask_server.py" "$K/rkllm_probe.py"

if [ "$WAS_RKLLM" = 1 ]; then
  systemctl start rkllm || echo "rkllm did not start; check journalctl -u rkllm" >&2
fi
if [ "$WAS_OPENAI" = 1 ]; then
  systemctl start rkllm-openai 2>/dev/null || true
fi

echo "Rollback to 1.2.3 complete."
