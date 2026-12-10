# BDY-G98 Armbian 6.1.157 — GPU（Mali-G610）用户态适配说明

> 当前推荐版本已更新为 **v7**（= v6 + RKLLM runtime 1.3.1）；本文描述的 GPU 部分与 v6 完全相同，
> v7 只是在 v6 之上替换了 RKLLM 用户态。RKLLM 部分见 `rkllm-runtime-1.3.1/README.md`。

- 目标镜像：`Armbian_26.11.0_rockchip_bdy-g98_trixie_6.1.157-rk3588_npu_gpu_server_2026.12.07_v6.img.gz`
- gz：`60129a665224b0ea7fb5f8d2cbbd5eaea24013c507bc87221f35e45a690c9a20`，1,146,812,610 bytes
- 解压后：`69a1a8243fe3ad6d0f4bc8ed59cc1f97b225aca08b5e581500381a166029eaf6`，3,699,376,128 bytes
- v6 = **v5 + GPU 用户态栈**，NPU / RKLLM / rkllm-openai / docker 全部按 v5 原样保留

## 内核侧本来就是齐的（v5/v6 相同）

| 项 | 实测 |
|---|---|
| 模块 | `/lib/modules/6.1.157-rk3588-flippy-2609a/kernel/drivers/gpu/arm/valhall/valhall_kbase.ko` |
| DDK 版本 | `g29p1-11eac0 (UK version 1.38)` |
| 设备树 | `gpu@fb000000` → `compatible = "arm,mali-valhall"`、`status = "okay"`、带 opp/power-domain/mali-supply |
| 模块别名 | `of:N*T*Carm,mali-valhall`（DT 能自动 modprobe） |
| 固件搜索名 | 模块内建默认名就是 **`g29p1-11eac0.mali_csffw.bin`**（DT 里没有 `firmware-name`） |

主线那套 `CONFIG_DRM_PANTHOR` / `CONFIG_DRM_PANFROST` 在这颗 6.1 BSP 内核里是 **not set**，
所以不能指望 Mesa 的 panthor/panfrost 兜底，只能用 Rockchip 的闭源 libmali。

## v6 相对 v5 的改动

1. **libmali（Arm 闭源 blob，来自 Armbian 官方打包）**
   `libmali-valhall-g610-g29p1-x11-wayland-gbm_1.9-1_arm64.deb`
   - 装到 `/usr/lib/aarch64-linux-gnu/libmali.so.0.9.0`（59.3 MB）
   - 同包带 `libEGL` / `libGLESv1_CM` / `libGLESv2` / `libMaliOpenCL` / `libMaliVulkan` / `libgbm` / `libwayland-egl` 的 wrapper，目录 `/usr/lib/aarch64-linux-gnu/mali/`，由 `/etc/ld.so.conf.d/00-aarch64-mali.conf` 加进搜索路径
   - blob 自报版本 `g29p1-11eac1`、`rk_so_ver: 7`，与内核 `g29p1-11eac0` 同属 g29p1 / UK 1.38 这一代
2. **固件按内核认的版本名补链**
   deb 自带 `/lib/firmware/mali_csffw.bin`（278,528 B，sha256 `60ffa376…`），但内核默认找的是带版本号的名字，所以额外建：
   ```
   /lib/firmware/g29p1-11eac0.mali_csffw.bin -> mali_csffw.bin
   /lib/firmware/g29p1-11eac1.mali_csffw.bin -> mali_csffw.bin   # blob 侧的版本号，冗余保险
   ```
   **这一步不能省**：镜像原来只有 `g29p0-00eac0.mali_csffw.bin` 和旧的 `mali_csffw.bin`，
   驱动 probe 能过，但真正起 CSF 固件时会找不到 `g29p1-11eac0…`。
3. **权限** `/etc/udev/rules.d/50-mali.rules`：`KERNEL=="mali0", MODE="0666"`（与 fnOS 的 `/dev/mali0` 权限一致，容器/普通用户可直接用）
4. **开机加载** `/etc/modules-load.d/mali.conf`：`valhall_kbase`（module 的 `softdep pre: memory_group_manager` 会自动带上依赖）
5. **OpenCL / Vulkan 运行库**：`ocl-icd-libopencl1 2.3.3-1`、`clinfo 3.0.25.02.14-1`、`libvulkan1 1.4.309.0-1`
   - OpenCL ICD：`/etc/OpenCL/vendors/mali.icd` → `libMaliOpenCL.so.1`
   - Vulkan ICD：`/usr/share/vulkan/icd.d/mali.json` → `libMaliVulkan.so.1`，API 1.3.276
6. **`/usr/local/bin/gpu-info`**：一键打印驱动版本、`/dev/mali0`、devfreq、ICD、`clinfo -l`、EGL/GLES/OpenCL 库路径
7. **`nputop` 更新**到修好的版本（md5 `0c3fb3bb380d406237174d863724a401`），GPU 行不再静默消失

## 为什么必须是 g29p1，不能拷 fnOS 的 libmali

| | fnOS（NAS 现网） | 我们 v6 |
|---|---|---|
| 内核 DDK | `g18p0-01eac0`（UK 1.18） | `g29p1-11eac0`（UK 1.38） |
| 用户态 | `libmali.so.1.9.0`（配 g18p0/g24p0 包） | `libmali-valhall-g610-g29p1-…` |

kbase 的 user/kernel（uKBD）版本必须对得上，跨代直接拷会 `open /dev/mali0` 失败。
本包来自 `armbian/libmali-rockchip` 的 release `v1.9-1-20260304-9b413d2`，是 Armbian 6.1 BSP
（就是 g29p1 这条线）配套的构建。

## 镜像内已完成的离线验证

- `dpkg -i` 四个包全部 `install ok installed`，`dpkg --audit` 无异常
- `ldconfig -p` 能解析：`libmali.so.0`、`libMaliOpenCL.so.1`、`libEGL.so.1`、`libGLESv2.so.2`、`libMaliVulkan.so.1`、`libgbm.so.1`、`libOpenCL.so.1`、`libvulkan.so.1`
- wrapper 的 `NEEDED`（`libmali-hook.so.0` / `libmali.so.0` / libdrm / libX11 / libstdc++）全部可解析
- 用镜像自己的 python3 ctypes 直接 `dlopen`：`libmali.so.0`、`libMaliOpenCL.so.1`、`libEGL.so.1`、`libGLESv2.so.2`、`libMaliVulkan.so.1` 全部 PASS，且 `eglGetDisplay` / `glGetString` / `clGetPlatformIDs` / `vk_icdGetInstanceProcAddr` 符号齐全
- `modprobe -S 6.1.157… --show-depends valhall_kbase` → 先 `memory_group_manager.ko` 再 `valhall_kbase.ko`
- 两轮 `e2fsck`（读写 + 只读复查）无待修项；gz 做了**全量解压回环 sha256 比对**

**离线无法证明的只剩一件事**：blob 与内核的 uKBD 是否真的握手成功。这必须上板看 `/dev/mali0` 与 `clinfo`。
在 qemu chroot 里 `clinfo` 会先打印 `No mali devices found`，随后 qemu-user 自己 segfault（没有 `/dev/mali0` 的正常表现），不作为硬件结论。

## 上板验证（刷 v6 或打 hotfix 后）

```bash
sudo gpu-info
# 期望：version: g29p1-11eac0 (UK version 1.38)
#       valhall_kbase 已加载
#       crw-rw-rw- /dev/mali0
#       gov=simple_ondemand, cur_freq 300/1000MHz
sudo clinfo          # 期望出现 "Mali-G610" 平台与 OpenCL 设备
sudo dmesg | grep -iE 'mali|kbase|csf'   # 期望 Probe / firmware boot 成功，无 version mismatch
```

如果 `/dev/mali0` 不存在：

```bash
sudo modprobe valhall_kbase
ls -l /sys/class/devfreq/fb000000.gpu
dmesg | tail -50
ls -l /lib/firmware/g29p1-11eac0.mali_csffw.bin
```

如果 dmesg 报 firmware load 失败，先确认 `g29p1-11eac0.mali_csffw.bin` 软链存在、指向 `mali_csffw.bin`。
如果报 user/kernel version mismatch，说明内核模块不是 g29p1/UK1.38，别混用别的 DDK 的 libmali。

## 已经刷了 v4 / v5 的板子：不用重刷，用 hotfix

目录：`gpu-hotfix/`

```bash
sudo bash install-gpu.sh
sudo reboot        # 如果 /dev/mali0 没立刻出现
```

脚本会先 `sha256sum -c SHA256SUMS` 校验全部 payload，再 `dpkg -i` 四个包、补固件软链、
装 udev/modules-load 规则、`ldconfig`、`modprobe valhall_kbase`，最后自动跑一遍 `gpu-info`。
只动用户态和配置，**不碰内核、不碰 NPU、不碰 rkllm**。

## 限制与注意

- **只适用于 6.1.157 BSP 内核**。镜像里保留的 6.18.66 mainline 内核 `DRM_PANTHOR/PANFROST` 是关闭的，libmali 在那边跑不起来。
- **不要**把 fnOS 的 `libmali.so.1.9.0` 拷过来（g18p0，uKBD 不匹配）。
- 内核模块以后如果升级 DDK 版本，`/lib/firmware/<new-version>.mali_csffw.bin` 软链要跟着改。
- `libmali` 是 Arm 闭源 blob，随包带了 `END_USER_LICENCE_AGREEMENT.txt`；本镜像只作你这批内网设备自用。
- `/dev/mali0` 是 0666，方便容器/普通用户；如果以后上多租户，改成 `0660 root:render` 并把用户加进 `render` 组。
- GPU 与 NPU 是两颗独立 IP：GPU 用户态不影响 `rknpu` 三核推理；`rkllm` 仍然走 NPU。
