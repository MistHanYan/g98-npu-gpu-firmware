# 第三方组件声明 / Third-Party Notice

本仓库根目录的 `LICENSE.md`（PolyForm Noncommercial License 1.0.0）**仅适用于本项目自行创作的内容**：
文档、构建/安装脚本、systemd unit、设备配置、打包与校验文件。

以下第三方组件**不适用**该许可证，仍分别遵循其上游许可条款；本项目仅按原样再分发（as-is），
不授予任何额外权利：

| 文件 / 位置 | 来源 | 上游许可 |
|---|---|---|
| `rkllm-runtime-1.3.1/librkllmrt.so`、`rkllm-1.3.1-hotfix/librkllmrt.so` | Rockchip RKLLM SDK 1.3.1 | Rockchip 专有许可 |
| `rkllm-runtime-1.3.1/rkllm.h`、`rkllm-1.3.1-hotfix/rkllm.h` | Rockchip RKLLM SDK 1.3.1 | Rockchip 专有许可 |
| `rkllm-1.3.1-hotfix/flask_server.py`、`gradio_server.py` | 基于 Rockchip RKLLM 示例修改 | Rockchip 示例条款 + 本项目修改部分 |
| `gpu-hotfix/libmali-valhall-g610-g29p1-x11-wayland-gbm_1.9-1_arm64.deb` | Arm libmali，经 armbian/libmali-rockchip 打包 | Arm 专有许可（Arm End User License） |
| `gpu-hotfix/clinfo_*.deb`、`libvulkan1_*.deb`、`ocl-icd-libopencl1_*.deb` | Debian 软件包 | 各自 Debian 版权文件（DFSG） |
| Release 中的 `*.img.gz` 固件镜像 | 含 Armbian/ophub 内核、Debian 用户空间、Rockchip 与 Arm 专有组件 | 各组件上游条款 |

## 关于固件镜像

Release 中发布的固件镜像是上述组件的集成打包产物。下载、刷写与使用镜像时，
除本项目的非商业限制外，还须遵守镜像内各上游组件的许可条款；本项目的
PolyForm Noncommercial 许可不改变、也不扩展这些上游权利。

## 商业授权

如需商业使用本项目自有内容，请通过 GitHub 联系仓库维护者（@MistHanYan）洽谈授权。
