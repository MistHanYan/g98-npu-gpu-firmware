#!/bin/bash
# GPU userspace hotfix for Armbian 6.1.157-rk3588 (BDY-G98, Mali-G610)
# Works on top of firmware v4/v5/v6; no reflash required.
set -e
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
cd "$(dirname "$0")"

KREL=$(uname -r)
case "$KREL" in
  6.1.157*) ;;
  *) echo "WARNING: this userspace matches the 6.1.157 BSP kernel; current kernel is $KREL" >&2 ;;
esac

echo "== verify payload =="
sha256sum -c SHA256SUMS

echo "== install packages =="
dpkg -i libmali-valhall-g610-g29p1-x11-wayland-gbm_1.9-1_arm64.deb \
        ocl-icd-libopencl1_2.3.3-1_arm64.deb \
        clinfo_3.0.25.02.14-1_arm64.deb \
        libvulkan1_1.4.309.0-1_arm64.deb

echo "== firmware versioned names (kernel default is g29p1-11eac0.mali_csffw.bin) =="
ln -sf mali_csffw.bin /lib/firmware/g29p1-11eac0.mali_csffw.bin
ln -sf mali_csffw.bin /lib/firmware/g29p1-11eac1.mali_csffw.bin

echo "== config =="
install -m 644 50-mali.rules /etc/udev/rules.d/50-mali.rules
install -m 644 mali.conf /etc/modules-load.d/mali.conf
install -m 755 gpu-info /usr/local/bin/gpu-info
[ -f nputop.py ] && install -m 755 nputop.py /usr/local/bin/nputop

ldconfig
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger --subsystem-match=mali 2>/dev/null || true
modprobe valhall_kbase 2>/dev/null || true
[ -e /dev/mali0 ] && chmod 666 /dev/mali0 2>/dev/null || true

echo "== status =="
/usr/local/bin/gpu-info || true
echo
echo "Done. If /dev/mali0 is missing, reboot once."
