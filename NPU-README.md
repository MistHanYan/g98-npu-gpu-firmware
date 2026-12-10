# BDY-G98 Armbian + RK3588 NPU 固件说明

> 最新推荐：**v7 = v6（NPU+GPU）+ RKLLM runtime 1.3.1 + 1.3.1 ABI 绑定**。
> v7 说明见 `rkllm-runtime-1.3.1/README.md`；已刷 v4/v5/v6 的板子可用
> `rkllm-1.3.1-hotfix/install-rkllm-1.3.1.sh` 热更新。本文 v5 及以下内容仍然有效。

- 基座：`Armbian_26.11.0_rockchip_bdy-g98_trixie_6.18.66_server_2026.12.01.img`
- 内核：**ophub `kernel_rk3588` 的 `6.1.157-rk3588-flippy-2609a`**（Rockchip BSP 6.1）
- 原 mainline `6.18.66-ophub` 的内核与 dtb 全部保留在盘上，三条 `ln -sfn` 可回退。

## v5：OpenAI 兼容层也打进固件了

v5 = v4 + `/opt/AiModel/rkllm/rkllm-openai.py` + `/etc/systemd/system/rkllm-openai.service`。
放进去的两份文件 md5 与 .161 上实机跑着的那份**完全一致**（`408ddf6d…` / `8875f1fa…`），
不是又改了一版。

和 `rkllm.service` 一样**默认 disable**——因为它的 unit 里有 `Wants=rkllm.service`，
一 enable 就会把吃 8.7 GiB 的后端一起拉起来，而镜像里本来就没有模型文件。拷完模型再开：

```bash
sudo systemctl enable --now rkllm rkllm-openai     # 后端 8080，OpenAI 接口 8090
```

适配层在**镜像自己的 python 3.13 环境里真跑过**（用一个复刻后端怪异行为的假后端，
端口 18080/18090，跑完即删，不留残留文件）：

| 测点 | 结果 |
|---|---|
| `GET /v1/models` | 正常返回模型列表 |
| `GET /health` | `backend: up` + ok/err/busy 计数 |
| 非流式带 `system` | 正常（验证 messages 折叠，原后端只吃 `messages[0]`） |
| 流式 | 重组回来正好 `你好喵`，3 帧，无重复无丢字，`finish_reason=stop`，有 `data: [DONE]` ← 后端每个 chunk 装的是**累计** delta，去重逻辑有效 |
| 后端 503 | 客户端**无感**：等 10s 后拿到 200（排队重试点解生效） |
| 超上下文 | HTTP **400** `context_length_exceeded`，报文里给出估算 token 数 |
| 阈值 | `MAX_PROMPT_TOKENS=4200`；中文 8000 字符放行、10500 拦截；英文 15000 拦截 |


## v4：刷完直接 ssh，不用再手工做基础配置

| 项 | 状态 | 怎么验的 |
|---|---|---|
| root 密码 | `123456` | 用镜像自己的 libcrypt 重算 shadow → `MATCH` |
| mist 账号 | `123456`，uid 1000，附加组 `sudo,docker,render,video` | 同上 `MATCH` |
| 时区 | `Asia/Shanghai`，`/etc/localtime` 与 `/etc/timezone` 一致 | chroot `date` → `CST +0800` |
| docker | `docker.io 26.1.5` + `docker-cli` + `containerd 1.7.24` + `runc 1.1.15`，`docker`/`containerd` 均 **enabled** | dpkg `install ok installed` |
| ssh | `ssh.service` enabled、`PermitRootLogin yes`、`UsePAM yes`、host key 齐 | `systemctl is-enabled ssh` |
| 模型运行栈 | `python3-flask`、`python3-requests`、`cifs-utils`、`libgomp1` 已装进镜像 | `import flask` → 3.1.1 |

刷完就能 `ssh root@<新IP>`（IP 由 DHCP 分配，去路由器或 `nmap -sn 192.168.100.0/24` 找）。
`armbian-firstrun.service` 是 `After=ssh.service`，只删重装 SSH host key（首次连会提示
known_hosts 变了），**不会覆盖密码和时区**，这点已经查过 `/usr/lib/armbian/armbian-firstrun`
第 111/113 行确认。

> 密码是 123456，只适合内网实验机；上生产网前至少 `passwd` 换掉，或者把
> `PermitRootLogin` 改成 `prohibit-password`。

### v4 顺手修掉的一个真 bug

v1–v3 里 `rkllm.service` 是打进固件的，但**镜像里没有 flask**，全新刷机后
`systemctl start rkllm` 会直接 `ModuleNotFoundError: No module named 'flask'`。
这个坑在 .161 上没暴露，是因为当时我手工 `apt-get install python3-flask` 过了。
v4 起 flask/requests 已在镜像里，`/opt/AiModel/rkllm/librkllmrt.so` 也在仿真下
dlopen 过，依赖齐全。

### docker 是否真能在这块板上跑（不是"装了就算"）

在同一内核的 .161 上实测过，不是看 config 推的：

```
modprobe 22 项(overlay/veth/br_netfilter/iptable_nat/xt_mark/xt_MASQUERADE/…)  全部 LOAD_OK
mount -t overlay …                             挂载成功，合并视图正确
stat -fc %T /sys/fs/cgroup                     cgroup2fs
systemctl start docker → docker info           Driver=overlay2
docker run --rm hello-world                    "Hello from Docker!"
ip -br addr show docker0                       UP 172.17.0.1/16
```

## 已在一台 G98 上实测通过（2026-12-05）

```
uname -r                                6.1.157-rk3588-flippy-2609a
cat /sys/kernel/debug/rknpu/version     RKNPU driver: v0.9.8
ls /dev/dri                             card0 card1 renderD128 renderD129   ← renderD129 = rknpu
rkllm_init                              ret=0，8.86GB 模型 9.3 秒加载完成
python3 flask_server.py                 15 秒就绪，常驻约 8.7 GiB
cat /sys/kernel/debug/rknpu/load        Core0: 83%  Core1: 83%  Core2: 82%   ← 三核真在算
```

模型：`Huihui-Qwen3-8B-abliterated-v2_W8A8_RK3588.rkllm`，8,863,851,060 B，
SHA256 `fa648bf52e180d6f076192f5c11a12697dcd2af69b2311905e3fdd207c1757d6`。

这一步在 NAS（fnOS 6.18 + 移植的 rknpu）上是失败的老大难：
`failed to allocate IOVA: -12` / `rknpu_gem_get_pages: dma map 3566731264 fail`。
换到这个 BSP 内核后 `ret=0`，说明瓶颈确实原先在主线的 iommu 侧。

## 为什么这版能带动 NPU

| 项 | 值 |
|---|---|
| `CONFIG_ROCKCHIP_RKNPU` | `=y`（编译进内核，无需 insmod） |
| `CONFIG_ROCKCHIP_RKNPU_DRM_GEM` | `=y` ← **关键** |
| `CONFIG_ROCKCHIP_RKNPU_DMA_HEAP` | not set |
| `modules.builtin` | 含 `kernel/drivers/rknpu/rknpu.ko` |
| dtb | BSP 版 `rk3588-bdy-g98.dtb`：`npu@fdab0000` 单节点三核，`compatible = "rockchip,rk3588-rknpu"`，`iommu@fdab9000` = `rockchip,iommu-v2` |

两个坑，别踩：

1. **不要用 ophub 仓库里的 `kernel-config/release/rk3588/config-6.1` 模板**，它是
   `RKNPU_DMA_HEAP=y` 且没开 DRM_GEM；驱动 `rknpu_drv.c` 写死
   `rk_dma_heap_find("rk-dma-heap-cma")`，而模板里 CMA 只有 256MB，RKNN 初始化必失败。
   见 ophub issue **#3496**（升到 6.1.141 后 NPU 不能用的就是这个原因，帖子推荐 6.1.118）。
2. **不要把 `rk35xx` 那份 config 整份套到 rk3588**，issue **#3646** 记录这样做会让 Rock 5B 起不来。
3. 主线上也有人靠改 dts 把 rknpu 塞进 6.18（issue **#3685**），但结果是**只剩 1 个核、没有 DVFS**，
   对三核 W8A8 模型没意义。

## 装完机后的部署步骤

模型不必预置在固件里，从 NAS 直接拉（别让 Windows 当中转，实测慢到 75KB/s）：

```bash
# v4 起 cifs-utils / python3-flask 已在镜像里，不用再 apt
printf 'username=mist\npassword=<你的NAS密码>\n' | sudo tee /root/.nascred >/dev/null
sudo chmod 600 /root/.nascred
sudo mkdir -p /mnt/nas && sudo mount -t cifs //192.168.100.136/emmc /mnt/nas \
     -o credentials=/root/.nascred,vers=3.0,ro
sudo cp /mnt/nas/AiModel/rkllm/*.rkllm /opt/AiModel/rkllm/
sha256sum /opt/AiModel/rkllm/*.rkllm      # 必须是 fa648bf5...1757d6
```

自检与起服务：

```bash
sudo python3 /opt/AiModel/rkllm/rkllm_probe.py            # 期望 ret=0
sudo systemctl start rkllm                                 # 见下，或手工起
curl -s http://127.0.0.1:8080/rkllm_chat \
  -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"你好，你是谁"}]}'
```

手工起（前台调试用）：

```bash
cd /opt/AiModel/rkllm/server && sudo python3 flask_server.py \
  --rkllm_model_path /opt/AiModel/rkllm/Huihui-Qwen3-8B-abliterated-v2_W8A8_RK3588.rkllm \
  --target_platform rk3588
```

systemd 单元 `/etc/systemd/system/rkllm.service` 已打进固件，但**默认 disable**，
因为常驻要吃掉约 8.7 GiB；单元里设了 `MemoryMax=13G`，避免 OOM 波及机器上别的服务。

```bash
sudo systemctl enable --now rkllm      # 确认要常驻再执行
sudo systemctl stop rkllm              # 停掉并释放内存
```

`flask_server.py` 里原版无条件执行的 `sudo bash fix_freq_rk3588.sh`（把 NPU 钉 1GHz、
三个 CPU cluster 钉最高频并禁用 cpuidle）已被我改成默认关闭，要跑分再 `RKLLM_FIX_FREQ=1`。

## 控制台监控

`nputop` 已打进固件（`/usr/local/bin/nputop`，配套 `/etc/sudoers.d/nputop` 只放行
读 `/sys/kernel/debug/rknpu`）。

```bash
sudo nputop        # CPU/NPU 三核/内存/温度，以及 rkllm 服务的 ActiveState 与占用
```

## 回退

盘上保留着：`vmlinuz-6.18.66-ophub`、`uInitrd-6.18.66-ophub`、`dtb-6.18.66-ophub/`、
以及原 `/boot/dtb` 真目录改名成的 `dtb-mainline-6.18.66/`。

```bash
sudo ln -sfn vmlinuz-6.18.66-ophub /boot/Image
sudo ln -sfn uInitrd-6.18.66-ophub /boot/uInitrd
sudo ln -sfn dtb-6.18.66-ophub     /boot/dtb
```

`fdtfile=rockchip/rk3588-bdy-g98.dtb` 两边同名，不用改。`boot.cmd` / `boot.scr` 全程未修改。

## 刷机

- 分区：`p1` BOOT 511MiB(ext4)、`p2` rootfs 2999MiB(ext4)，首次启动 Armbian 自动扩容（实测已扩到 229G）。
- 刷坏兜底：`G98\G98-SPI\G98-Recovery_ONLY-SPI\{recovery,uboot}-g98_only-spi.img`。
- 建议先只刷一台，跑完上面自检再批量铺。

## 版本差异

| 版本 | 内容 |
|---|---|
| v1 | 首个能跑 NPU 的版本；`/opt/AiModel` 属主和 probe 路径有 bug，废弃 |
| v2 | 修属主 + probe 路径 |
| v3 | 加 `nputop`、`sudoers.d/nputop`、`rkllm.service`（默认 disable） |
| v4 | 加 root/mist 密码、时区、docker 全套并 enable；**补上 v1–v3 缺的 flask/requests/cifs-utils/libgomp1** |
| v5 | 加 `rkllm-openai.py` + `rkllm-openai.service`（默认 disable），并在镜像内用假后端实跑验证过流式去重/503 排队/超限拦截 |

## 实测性能与带宽天花板（192.168.100.161，2026-12-05 复测）

token 数用真 Qwen3 分词器（vocab 151643）数的，不是字符换算猜的。

**结论先放这里：8B 的 3.1–3.5 tok/s 不是配置问题，是这台机器 LPDDR4X 带宽的天花板。**

| 指标 | 实测 |
|---|---|
| 8B 解码（非流式） | **3.12 tok/s**（465 token / 149.1s） |
| 8B 解码（流式） | **3.18 tok/s**（同答案 465 token / 146.1s） |
| 8B 解码（performance 调频） | 3.52 tok/s（196.10/196.33/196.24s，离散 0.1%） |
| **4B 解码（同 prompt 同方法）** | **5.72 tok/s**（677 token / 118.3s） |
| 4B/8B 实测比 | **1.83**（下面字节模型预测 1.88，差 3%） |
| 预填充 | 约 75 tok/s（450 token/6.84s、1330 token/19.14s 拟合） |
| **最大上下文** | **4096 token，烘在 .rkllm 里**（工具链允许到 16384，需 32 的倍数） |
| 上限实证 | 3970 token 正常；7050 token 后端**静默返回空**（HTTP 200 空 choices） |
| 并发 | 单实例串行，适配层排队（3 并发全 200：0.77/1.72/2.68s） |
| 常驻内存 | 8.5–8.7 GiB（换模型时见过 11.1 GiB 峰值） |
| 温度 | 空闲 27.8℃，推理中 29.6–31.5℃，无降频 |

### 为什么这就是顶（数据都在这台板子上现测的）

按 Qwen3 真实 config 算每个 token 必须从内存读过的权重（W8A8 = 1 B/参数，
embedding 每 token 只取一行所以不算）：

| 模型 | 层权重 | lm_head | 每 token 必读 |
|---|---|---|---|
| Qwen3-8B（36层 h4096 i12288，未绑定） | 6.946 GB | 0.622 GB | **7.568 GB** |
| Qwen3-4B（36层 h2560 i9728，绑定） | 3.633 GB | 0.389 GB | **4.022 GB** |

- 带宽受限模型预测：4B 应为 8B 的 7.568/4.022 = **1.88 倍**；实测 **1.83 倍**。
- 两个模型反推出的持续带宽几乎同一个数：8B `3.12×7.568 = 23.6 GB/s`，
  4B `5.72×4.022 = 23.0 GB/s` —— 这就是"瓶颈在带宽"的直接证据。
- 同机多线程实测 CPU 侧可达 **22.4 GB/s**（8 线程，DMC 2112MHz），
  LPDDR4X-4266 理论 34.1 GB/s。8B 的绝对上限 = 34.1/7.568 ≈ **4.5 tok/s**，
  按能真正跑到的带宽算 ≈ **3.0–3.6 tok/s**。我们已经贴着它了。

排除掉的嫌疑（都是边生成边采样，不是看 config 推的）：

| 嫌疑 | 实测 |
|---|---|
| NPU 没满频 | `cur_freq = 1000000000`，上限就是 1GHz，顶格 |
| DMC 卡在低频 | 空闲 528MHz，**生成中立即升到 2112MHz（最高档）** |
| 核数没用满 | Core0/1/2 全程 82–85% |
| 温度墙 | 27.8 → 31.5℃ |
| 换页/OOM | `VmSwap 0`、`pswpin 0`、无 OOM 记录 |
| 后端流式序列化开销（累计 delta 是 O(n²)） | 首 150 段 6.85 → 末 150 段 6.23，只掉 **9%**，不是主因 |

**想更快只有三条路**：换 4B（实测 5.72 tok/s，文件已在 `/opt/AiModel/rkllm/`）；
或加 RK1828 协处理器（3D 堆叠内存，公开实测 8B 可到 60 tok/s）；
或等 W4A16——**注意社区多处记录 RK3588 的 NPU 只支持 W8A8 激活，W4A16 是
RK3576/RK3562 的路子**（没有 A16 点积单元）。我没实测验证这条，工具链 Python 层
的 dtype 表里没有平台约束，真要确认得拿现成的 4B 转一版 w4a16（约 40–60 分钟）再上板。

### 两个测量陷阱，别再踩

1. **后端一帧 ≠ 一个 token**。它每次 callback 只 append 一条 delta，但中文实测
   **1.82 条 delta 才等于 1 个真 token**（848 帧对应 465 token）。数流式行数当 token
   数会虚高 80%（我一度算出"5.8 tok/s"就是这么来的）。要么数真分词器，要么用非流式。
2. **原始流是 O(n²) 体积**：一个 3497 字符的回答，后端裸流有 **644 MB**，因为每帧都把
   已有的全部 delta 重发一遍。所以务必走 `rkllm-openai` 适配层（它有 `seen` 游标只转发新增），
   别直接吞 8080 的裸流。


注意 `max_tokens` / `temperature` 客户端传了**不生效**——后端启动时就固定
（`max_new_tokens=4096, top_k=1, top_p=0.9, temperature=0.8`）。要改只能改
`flask_server.py` 重启服务。

### OpenAI 兼容层

`/opt/AiModel/rkllm/rkllm-openai.py` + `rkllm-openai.service`，端口 **8090**，
纯协议转换、不额外加载模型（只占 ~12MB）。
**v5 起这两个文件已在固件里**（v3/v4 没有），但默认 disable，要 `systemctl enable --now rkllm-openai`。

```python
from openai import OpenAI
c = OpenAI(base_url="http://192.168.100.161:8090/v1", api_key="***")
r = c.chat.completions.create(model="qwen3-8b-abliterated",
        messages=[{"role":"system","content":"每句话结尾加喵"},
                  {"role":"user","content":"今天天气不错"}])
print(r.choices[0].message.content)
```

它专门修了原后端的三个坑：只处理 `messages[0]`（带 system 会返回空）、
流式不是标准 SSE（无 `data: ` 前缀且 delta 累计重复）、以及超上下文静默空返回
（现在提前拦成 HTTP 400 并给出 token 估算）。
