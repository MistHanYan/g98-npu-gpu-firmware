#!/bin/bash
# RKLLM runtime 1.3.1 + ABI-patched bindings for BDY-G98 Armbian 6.1.157.
# Works on top of firmware v4/v5/v6; no reflash required.
set -e

[ "$(id -u)" = "0" ] || { echo "run as root" >&2; exit 1; }
cd "$(dirname "$0")"

FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

echo "== verify payload =="
sha256sum -c SHA256SUMS

K=/opt/AiModel/rkllm
S=$K/server
FLASK=$S/flask_server.py
GRADIO=$S/gradio_server.py
PROBE=$K/rkllm_probe.py
LIB1=$K/librkllmrt.so
LIB2=$S/lib/librkllmrt.so

MD5_FLASK_123=a397ea4511f922e28d27aa234434628a
MD5_GRADIO_123=f1cb3d30b3bdda0917897c8cbcbae49c
MD5_PROBE_123=9171452e430e88f6f5441a01cecaff1b
MD5_LIB_123=b243720f1434af73ca825bb840fe3c47
MD5_FLASK_131=3392ecbe2ef84364e2c039e72e0a945a
MD5_GRADIO_131=c259a91ac13ffd964fbb74aa99a2aa5d
MD5_PROBE_131=ee41ad08f9d1e45d159bb70214550a2a
SHA_LIB_131=f25e9b099db08aaacd0a3ac62b4697d3951d6ae61ae41ea09f6702cfa89eb32c

md5of() { md5sum "$1" | awk '{print $1}'; }
shaof() { sha256sum "$1" | awk '{print $1}'; }

for f in "$FLASK" "$GRADIO" "$PROBE" "$LIB1" "$LIB2"; do
  [ -f "$f" ] || { echo "missing $f" >&2; exit 1; }
done

FB=$(md5of "$FLASK"); GB=$(md5of "$GRADIO"); PB=$(md5of "$PROBE")
L1MD5=$(md5of "$LIB1"); L2MD5=$(md5of "$LIB2")
L1SHA=$(shaof "$LIB1"); L2SHA=$(shaof "$LIB2")

validate_py() {
  local name=$1 cur=$2
  if [ "$cur" != "$3" ] && [ "$cur" != "$4" ] && [ "$FORCE" != 1 ]; then
    echo "$name: current md5=$cur is neither 1.2.3 nor patched 1.3.1" >&2
    echo "       rerun with --force to overwrite (a .pre-1.3.1.bak backup will be kept)" >&2
    exit 1
  fi
}
validate_py flask_server.py "$FB" "$MD5_FLASK_123" "$MD5_FLASK_131"
validate_py gradio_server.py "$GB" "$MD5_GRADIO_123" "$MD5_GRADIO_131"
validate_py rkllm_probe.py "$PB" "$MD5_PROBE_123" "$MD5_PROBE_131"
for pair in "$L1MD5:$L1SHA" "$L2MD5:$L2SHA"; do
  m=${pair%:*}; s=${pair#*:}
  if [ "$s" != "$SHA_LIB_131" ] && [ "$m" != "$MD5_LIB_123" ] && [ "$FORCE" != 1 ]; then
    echo "librkllmrt.so: current md5=$m sha256=$s is neither 1.2.3 nor 1.3.1" >&2
    echo "       rerun with --force to overwrite (a .pre-1.3.1.bak backup will be kept)" >&2
    exit 1
  fi
done

if [ "$FB" = "$MD5_FLASK_131" ] && [ "$GB" = "$MD5_GRADIO_131" ] && \
   [ "$PB" = "$MD5_PROBE_131" ] && [ "$L1SHA" = "$SHA_LIB_131" ] && [ "$L2SHA" = "$SHA_LIB_131" ]; then
  echo "already at RKLLM 1.3.1 + patched bindings; nothing to do"
  exit 0
fi

WAS_RKLLM=0; WAS_OPENAI=0
systemctl is-active --quiet rkllm && WAS_RKLLM=1 || true
systemctl is-active --quiet rkllm-openai && WAS_OPENAI=1 || true
if [ "$WAS_RKLLM" = 1 ] || [ "$WAS_OPENAI" = 1 ]; then
  echo "== stopping rkllm services (was: rkllm=$WAS_RKLLM openai=$WAS_OPENAI) =="
  systemctl stop rkllm-openai rkllm 2>/dev/null || true
fi

apply_py() {
  local src=$1 dst=$2 md5123=$3 md5131=$4
  local cur; cur=$(md5of "$dst")
  if [ "$cur" = "$md5131" ]; then
    echo "skip $dst (already 1.3.1)"
    return
  fi
  if [ "$cur" = "$md5123" ]; then
    [ -f "$dst.1.2.3.bak" ] || cp -a "$dst" "$dst.1.2.3.bak"
  else
    [ -f "$dst.pre-1.3.1.bak" ] || cp -a "$dst" "$dst.pre-1.3.1.bak"
  fi
  cat "$src" > "$dst"
  echo "installed $dst"
}

apply_lib() {
  local src=$1 dst=$2
  local cursha curmd5
  cursha=$(shaof "$dst"); curmd5=$(md5of "$dst")
  if [ "$cursha" = "$SHA_LIB_131" ]; then
    echo "skip $dst (already 1.3.1)"
    return
  fi
  if [ "$curmd5" = "$MD5_LIB_123" ]; then
    [ -f "$dst.1.2.3.bak" ] || cp -a "$dst" "$dst.1.2.3.bak"
  else
    [ -f "$dst.pre-1.3.1.bak" ] || cp -a "$dst" "$dst.pre-1.3.1.bak"
  fi
  cat "$src" > "$dst"
  echo "installed $dst"
}

echo "== installing =="
apply_lib librkllmrt.so "$LIB1"
apply_lib librkllmrt.so "$LIB2"
apply_py flask_server.py "$FLASK" "$MD5_FLASK_123" "$MD5_FLASK_131"
apply_py gradio_server.py "$GRADIO" "$MD5_GRADIO_123" "$MD5_GRADIO_131"
apply_py rkllm_probe.py "$PROBE" "$MD5_PROBE_123" "$MD5_PROBE_131"

echo "== py_compile =="
python3 - "$FLASK" "$GRADIO" "$PROBE" <<'PY'
import py_compile, sys
for p in sys.argv[1:]:
    py_compile.compile(p, cfile='/tmp/_rkllm_131_chk.pyc', doraise=True)
    print('OK', p)
PY

echo "== version =="
printf '1.3.1\n' > "$K/RKLLM-RUNTIME-VERSION"
sha256sum "$LIB1" "$LIB2"
strings -a "$LIB2" | grep -E '^1\.3\.1$|^0\.9\.7$' | sort -u

if [ "$WAS_RKLLM" = 1 ]; then
  echo "== restarting rkllm =="
  if ! systemctl start rkllm; then
    echo "rkllm failed to start; recent journal:" >&2
    journalctl -u rkllm -n 60 --no-pager >&2 || true
    echo "rollback with: bash rollback-rkllm-1.2.3.sh" >&2
    exit 1
  fi
fi
if [ "$WAS_OPENAI" = 1 ]; then
  systemctl start rkllm-openai 2>/dev/null || true
fi

echo
echo "Done. runtime=1.3.1, bindings patched."
echo "If rkllm was not running, start it when the model is ready: sudo systemctl start rkllm"
echo "Rollback: bash rollback-rkllm-1.2.3.sh"
