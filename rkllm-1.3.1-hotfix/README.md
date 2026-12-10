# RKLLM 1.3.1 热更新包（BDY-G98 Armbian 6.1.157）

给已经刷了 **v4 / v5 / v6** 的 G98 用，不用重刷固件。只替换用户态 runtime 和 Python
ctypes 绑定，**不动内核、不动 NPU 驱动、不动 GPU、不动模型文件**。

## 为什么不能只换 librkllmrt.so

1.3.1 的 C ABI 相对 1.2.3 改了结构体：

| 结构体 | 1.2.3 | 1.3.1 |
|---|---|---|
| `RKLLMParam` | 208 B，含 `img_start/img_end/img_content` | **184 B**，新增 `ignore_eos_token`，删除 `img_*` |
| `RKLLMInferParam` | 32 B | **40 B**，新增 `sampling_params`、`max_new_tokens` |
| `RKLLMMultiModalInput` | 48 B | **192 B**，image/video/audio 三组嵌套结构 |
| `RKLLMInput` | 64 B | **208 B**（union 跟着变大） |

只换 `.so` 会让 `rkllm_init` / `rkllm_run` 读到错位的参数。这个包里已经带了三份改好的
Python 文件（`flask_server.py` / `gradio_server.py` / `rkllm_probe.py`）。

## 内容

| 文件 | 说明 |
|---|---|
| `librkllmrt.so` | RKLLM runtime 1.3.1（aarch64），sha256 `f25e9b09…` |
| `flask_server.py` | 已适配 1.3.1 ABI（md5 `3392ecbe…`） |
| `gradio_server.py` | 已适配 1.3.1 ABI（md5 `c259a91a…`） |
| `rkllm_probe.py` | 已适配 1.3.1 ABI（md5 `ee41ad08…`） |
| `rkllm.h` | 1.3.1 C 头文件，供对照 |
| `RKLLM-1.3.1-NOTES.md` | 板上留档：版本、备份、回滚命令 |
| `install-rkllm-1.3.1.sh` | 安装脚本（带校验、备份、py_compile、按原状态重启） |
| `rollback-rkllm-1.2.3.sh` | 一键回滚到 1.2.3 |

## 安装

```bash
cd /path/to/rkllm-1.3.1-hotfix
sudo bash install-rkllm-1.3.1.sh
```

脚本会：

1. `sha256sum -c SHA256SUMS` 校验全部 payload；
2. 检查目标文件是不是已知的 1.2.3 版本（如果被手改过，会拒绝；确认要覆盖就加 `--force`，
   仍会留 `.pre-1.3.1.bak`）；
3. 把 1.2.3 的文件备份成 `*.1.2.3.bak`（如果还没有）；**不会覆盖已有备份**；
4. 替换两份 runtime（`/opt/AiModel/rkllm/librkllmrt.so`、`server/lib/librkllmrt.so`）
   和三份 Python 文件；
5. `py_compile` 检查语法；
6. 如果 `rkllm` 原本在跑，重启它（会重新加载 8.7 GiB 模型）；原本没跑就保持停止。

> `rkllm.service` / `rkllm-openai.service` 出厂都是 **disable**，所以全新刷的板子打完
> hotfix 不会自动加载模型；等你把模型放好再 `systemctl start rkllm`。

## 回滚

```bash
sudo bash rollback-rkllm-1.2.3.sh
```

恢复全部 `*.1.2.3.bak`，并把 `RKLLM-RUNTIME-VERSION` 改回 1.2.3；原本在跑的服务会重新拉起。

## 兼容性

- 内核 `rknpu` **0.9.8** ≥ 1.3.1 runtime 要求的最低 **0.9.7**，驱动不用动。
- 1.3.1 runtime 依赖 `libgomp.so.1`（v4 起镜像已带 `libgomp1`）。
- 现有 8B 模型是 toolkit **1.2.3** 转的；runtime 向后兼容，预期可继续加载。
  上板后建议先跑一次：
  ```bash
  sudo python3 /opt/AiModel/rkllm/rkllm_probe.py /opt/AiModel/rkllm/Huihui-Qwen3-8B-abliterated-v2_W8A8_RK3588.rkllm
  ```
  看到 `rkllm_init -> ret=0` 即正常；若失败直接 `rollback-rkllm-1.2.3.sh`。
- 1.3.1 toolkit 转出的模型（比如 WSL 里那个 4B 1.3.1 模型）在 1.2.3 runtime 上会被拒绝，
  打上本 hotfix 后才能加载。

## 离线验证记录

在 v7 镜像里用 qemu chroot 做过：

- 三份 Python 文件 `py_compile` 通过；
- patched ctypes 布局与 1.3.1 C 头文件逐字段一致：
  `RKLLMParam size=184, extend=60`；`RKLLMInferParam size=40, sampling=24, keep=32`;
  `RKLLMMultiModalInput size=192`；`RKLLMInput size=208`；
- 真正 `dlopen` 1.3.1 runtime 并调用 `rkllm_createDefaultParam()`，返回的 184 字节结构
  字段全部合理（1.3.1 默认：`max_context_len=512, max_new_tokens=512, top_k=40,
  skip_special_token=true, ignore_eos_token=false, is_async=false, n_batch=1`）；
- 1.3.1 runtime 对 1.3.1 模型在 chroot 里只报 `failed to open rknpu module`（没有 NPU 设备），
  没有报模型版本不兼容。

**未验证**：1.2.3 转的 8B 模型在 1.3.1 runtime 上的真实 `rkllm_init`，需要上板。
