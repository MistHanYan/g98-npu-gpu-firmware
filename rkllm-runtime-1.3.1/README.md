# RKLLM Runtime 1.3.1（aarch64）与当前 NPU 驱动的兼容性

> **2026-12-07 更新**：v7 固件已内置本 runtime + 1.3.1 ABI 绑定（`..._v7.img.gz`，
> gz sha256 `10e3e6d1eaeca321c3df9e2aee96a7e092bbbda3b17873c9cd09e05cec7ba627`）。
> 已刷 v4/v5/v6 的板子不用重刷，直接用 `../rkllm-1.3.1-hotfix/install-rkllm-1.3.1.sh`。

## 结论（先看这三条）

1. **内核 NPU 驱动支持 1.3.1**：板上的 `rknpu` 是 **v0.9.8**，而 `librkllmrt.so` 1.3.1 自己声明的最低驱动是 **0.9.7**（二进制里有
   `Mismatch driver version ... requires driver version >= 0.9.7` 和 `W rkllm: Warning: Your rknpu driver version is too low`）。
   0.9.8 ≥ 0.9.7，所以**驱动这一层不是障碍**，不需要换内核。
2. **但当前板载 runtime 是 1.2.3，不能加载 1.3.1 toolkit 转出的模型**：
   1.2.3 的 `librkllmrt.so` 里有明确检查
   `E rkllm: The rkllm-runtime version is lower than the rkllm-toolkit version. Please update rkllm-runtime to 1.3.1 or higher.`
   也就是说模型头里的 toolkit 版本是 1.3.1 时，运行时会直接拒绝。
3. **不能只把 `librkllmrt.so` 换掉就完事**：1.3.1 的 C ABI 结构体相对 1.2.3 改了字段，而镜像里的
   `/opt/AiModel/rkllm/server/flask_server.py` 是用 1.2.3 的 ctypes 结构体写的。只换 .so 会让
   `rkllm_init` / `rkllm_run` 读到错位的参数，可能报错或崩溃。要上 1.3.1，必须**runtime + Python 绑定一起改**。

## 版本对照

| 层 | 当前 v6 镜像 | 1.3.1 要求/提供 | 结论 |
|---|---|---|---|
| 内核 rknpu | **0.9.8** | runtime 要求 ≥ **0.9.7** | ✅ 满足 |
| librkllmrt.so | **1.2.3**（md5 `b243720f1434af73ca825bb840fe3c47`） | 本目录 1.3.1（sha256 `f25e9b09…`） | 要跑 1.3.1 模型需替换 |
| rkllm-toolkit（PC 侧） | 1.2.3 用于现有 8B；1.3.1 wheel 在 `/root/rkllm/rkllm_toolkit-1.3.1-cp311-cp311-linux_x86_64.whl` | 1.3.1 | 转换本身与板端驱动无关 |
| 模型格式 | 现有 8B 为 1.2.3 | runtime ≥ toolkit 版本即可 | 1.2.3 模型可在 1.3.1 runtime 上跑（向后兼容，建议实测） |
| libgomp.so.1 | v4 起镜像已带 `libgomp1` | 1.3.1 runtime 的 `NEEDED` | ✅ 满足 |

## 1.2.3 → 1.3.1 的 ABI 差异（必须同步改 ctypes）

`RKLLMExtendParam` 未变（`reserved[104]` 保持）；`RKLLMResult` 也未变。变化在这两个：

### RKLLMParam

```c
// 1.3.1
typedef struct {
    const char* model_path;
    int32_t max_context_len;
    int32_t max_new_tokens;
    int32_t top_k;
    int32_t n_keep;
    float top_p;
    float temperature;
    float repeat_penalty;
    float frequency_penalty;
    float presence_penalty;
    int32_t mirostat;
    float mirostat_tau;
    float mirostat_eta;
    bool skip_special_token;
    bool ignore_eos_token;      // ← 新增（1.2.3 没有）
    bool is_async;              // ← 位置相对 1.2.3 前移
    RKLLMExtendParam extend_param;
} RKLLMParam;
```

1.2.3 里 `is_async` 后面还有 `img_start` / `img_end` / `img_content` 三个 `const char*`，**1.3.1 已删除**。
所以老绑定里这三个字段会让 `extend_param` 整体错位。

### RKLLMInferParam

```c
// 1.3.1
typedef struct {
    RKLLMInferMode mode;
    RKLLMLoraParam* lora_params;
    RKLLMPromptCacheParam* prompt_cache_params;
    RKLLMSamplingParam* sampling_params;  // ← 新增
    int keep_history;
    int32_t max_new_tokens;               // ← 新增（<=0 表示用 init 时的值）
} RKLLMInferParam;
```

老绑定只有 `mode/lora_params/prompt_cache_params/keep_history`，传给 1.3.1 runtime 时后两个字段会读越界。

## 板上要改哪些文件

当前（v4/v5/v6 都一样）有两份 runtime，**都要换**：

```text
/opt/AiModel/rkllm/server/lib/librkllmrt.so   # flask_server.py 用 ctypes.CDLL('lib/librkllmrt.so') 加载（WorkingDirectory=server/）
/opt/AiModel/rkllm/librkllmrt.so              # rkllm_probe.py / 工具会搜到
```

Python 绑定位置：

- `/opt/AiModel/rkllm/server/flask_server.py` — `RKLLMExtendParam` 第 37 行、`RKLLMParam` 第 48 行、`RKLLMInferParam` 第 127 行附近，按上面 1.3.1 字段改；
- `/opt/AiModel/rkllm/rkllm_probe.py` — 内部也有一份结构体，若还要用它自检，同样要改；
- `rkllm-openai.py` 是对 Flask 后端的 HTTP 适配层，不直接绑 runtime，通常不用动。

## 升级步骤（确认要做 1.3.1 时）

```bash
# 1) 备份
sudo cp -a /opt/AiModel/rkllm/server/lib/librkllmrt.so /opt/AiModel/rkllm/server/lib/librkllmrt.so.1.2.3.bak
sudo cp -a /opt/AiModel/rkllm/librkllmrt.so              /opt/AiModel/rkllm/librkllmrt.so.1.2.3.bak

# 2) 停服务（模型常驻 ~8.7 GiB，必须先停）
sudo systemctl stop rkllm-openai rkllm 2>/dev/null || true

# 3) 换 runtime
sudo install -m 755 librkllmrt.so /opt/AiModel/rkllm/server/lib/librkllmrt.so
sudo install -m 755 librkllmrt.so /opt/AiModel/rkllm/librkllmrt.so

# 4) 改 flask_server.py 的 ctypes 结构体（见上面的 ABI 差异）
#    改完先 py_compile 一下
sudo python3 -m py_compile /opt/AiModel/rkllm/server/flask_server.py

# 5) 起服务并看 rkllm_init
sudo systemctl start rkllm
sudo journalctl -u rkllm -n 100 --no-pager
```

如果只是想继续跑现有 8B，**保持 1.2.3 不动**是最稳的；驱动 0.9.8 对 1.2.3、1.3.1 都满足最低要求，升级唯一收益是能跑 1.3.1 toolkit 的新模型/新特性。

## 回滚

```bash
sudo systemctl stop rkllm rkllm-openai 2>/dev/null || true
sudo cp -a /opt/AiModel/rkllm/server/lib/librkllmrt.so.1.2.3.bak /opt/AiModel/rkllm/server/lib/librkllmrt.so
sudo cp -a /opt/AiModel/rkllm/librkllmrt.so.1.2.3.bak              /opt/AiModel/rkllm/librkllmrt.so
sudo systemctl start rkllm
# 同时把 flask_server.py 的结构体改回 1.2.3 版本
```

## 文件

| 文件 | 说明 | sha256 |
|---|---|---|
| `librkllmrt.so` | RKLLM runtime **1.3.1**, aarch64, 7,674,816 B | `f25e9b099db08aaacd0a3ac62b4697d3951d6ae61ae41ea09f6702cfa89eb32c` |
| `rkllm.h` | 1.3.1 C 头文件（结构体对照用） | `4ad19442de58df1b7d1ed0884ed75b8d4b5107cc4e75b7e44900b1f95a32c57c` |

来源：`https://github.com/airockchip/rknn-llm`，tag `release-v1.3.1`，路径
`rkllm-runtime/Linux/librkllm_api/aarch64/librkllmrt.so`。

## 与本项目的具体对应

- 现有 8B：`Huihui-Qwen3-8B-abliterated-v2_W8A8_RK3588.rkllm` 是 **toolkit 1.2.3** 转的，头部版本 1.2.3；1.2.3 runtime 能跑。
- WSL 里的 4B：`/root/rkllm/qwen3-4b-instruct-2507-heretic_w8a8_rk3588.rkllm` 是 **toolkit 1.3.1** 转的（4.85 GB）；**当前板端 1.2.3 runtime 会拒绝它**，正是上面那条 runtime < toolkit 检查。
- 如果要重转 8B 的 8192 上下文并继续用 1.3.1 toolkit，就必须按本文把 runtime + flask 绑定一起升级，否则转出来也跑不了。
