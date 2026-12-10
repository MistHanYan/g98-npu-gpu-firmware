# BDY-G98 (RK3588) Armbian NPU + GPU + RKLLM 固件工程

BDY-G98 / RK3588 开发板的 Armbian 6.1.157 BSP 固件工程：在 Rockchip BSP 内核上打通
**RK3588 NPU（rkllm 服务）** 与 **Mali-G610 GPU（Arm 闭源 libmali）**，并提供 RKLLM
runtime 1.3.1 的升级/回滚方案。目标设备是 16 GiB 的 BDY-G98 NAS 实验机。

- 基座：`Armbian_26.11.0_rockchip_bdy-g98_trixie_6.18.66_server_2026.12.01.img`
- 内核：ophub `kernel_rk3588` 的 `6.1.157-rk3588-flippy-2609a`（Rockchip BSP 6.1）

## 版本

| 版本 | 内容 |
|---|---|
| v3 | NPU / rkllm 基础栈 |
| v4 | root/mist 密码、时区、docker 全套，补齐 flask/requests/cifs-utils/libgomp1 |
| v5 | OpenAI 兼容层 `rkllm-openai.py` + `rkllm-openai.service` |
| v6 | GPU 用户态：libmali-g610-g29p1 + CSF 固件按版本名补链 + udev/modules-load 配置 |
| v7 | v6 + RKLLM runtime 1.3.1 + 1.3.1 ABI 绑定（`librkllmrt.so` 与 ctypes 结构体成对替换） |

当前推荐：**v7**。镜像以 Release 资产形式发布（`*.img.gz`），仓库内只保留文档、脚本、
hotfix 载荷与校验和。

## 目录

| 路径 | 说明 |
|---|---|
| `NPU-README.md` | NPU/rkllm 固件全量说明、实测性能与刷机/部署步骤 |
| `GPU-README.md` | Mali-G610 GPU 用户态适配说明（libmali、固件链、权限、加载） |
| `rkllm-runtime-1.3.1/` | RKLLM runtime 1.3.1 载荷：`librkllmrt.so`、`rkllm.h`、说明与 SHA256 |
| `rkllm-1.3.1-hotfix/` | v4/v5/v6 热更新包：替换 runtime + 3 个 Python 绑定，含回滚脚本 |
| `gpu-hotfix/` | v4/v5 热更新包：4 个 deb、固件链修复、`gpu-info`、`nputop.py` |
| `nputop.py` | NPU 负载监控 |
| `rkllm-openai.py` / `*.service` | OpenAI 兼容层及其 systemd unit |
| `SHA256SUMS.txt` | 本目录全部产物的校验和 |

## 热更新（已刷 v4/v5/v6 的板子无需重刷）

```bash
# GPU 用户态（v4/v5）
sudo ./gpu-hotfix/install-gpu.sh

# RKLLM 1.3.1（v4/v5/v6）
sudo ./rkllm-1.3.1-hotfix/install-rkllm-1.3.1.sh
# 回滚
sudo ./rkllm-1.3.1-hotfix/rollback-rkllm-1.2.3.sh
```

脚本会先校验包内 `SHA256SUMS`，备份原文件为 `*.1.2.3.bak`，只在服务原本处于 active
状态时才重启。

## 校验和（v7）

```
gz  sha256 10e3e6d1eaeca321c3df9e2aee96a7e092bbbda3b17873c9cd09e05cec7ba627  1,135,954,840 B
raw sha256 e3a3ee4905e11457b3a00fe721c07c1009c2b6071b10ab9a19e77d23882c91f1  3,699,376,128 B
```

> 说明：GPU 的实际硬件握手（`/dev/mali0` + `clinfo`）与 1.2.3 转换的 8B 模型在
> 1.3.1 runtime 下的加载仍待上板验证，详见各 README 的“未验证”小节。

## 许可证 / License

本项目自有内容（文档、脚本、配置、打包与校验文件）采用
**[PolyForm Noncommercial License 1.0.0](LICENSE.md)：禁止任何商业用途**。
商业授权请联系仓库维护者（@MistHanYan）。

第三方二进制（Rockchip `librkllmrt.so` / `rkllm.h`、Arm `libmali`、Debian 软件包等）
**不适用**本许可证，仍遵循各自上游条款，详见 [NOTICE.md](NOTICE.md)。
Release 中的固件镜像包含上述第三方组件，刷写与使用须同时遵守其上游许可。

> 注意：带“禁止商用”条款的许可证不属于 OSI 定义的开源许可证，本项目属于
> source-available（源码公开、非商业可用）。
