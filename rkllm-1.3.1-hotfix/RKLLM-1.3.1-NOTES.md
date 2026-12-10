# RKLLM runtime 1.3.1（2026-12-07）

- 板端 runtime：`librkllmrt.so` = **1.3.1**（sha256 `f25e9b099db08aaacd0a3ac62b4697d3951d6ae61ae41ea09f6702cfa89eb32c`）
  - `/opt/AiModel/rkllm/librkllmrt.so`
  - `/opt/AiModel/rkllm/server/lib/librkllmrt.so`（flask_server.py 实际加载的那份）
- 旧版备份：同目录 `*.1.2.3.bak`（runtime、flask_server.py、gradio_server.py、rkllm_probe.py）
- Python 绑定已适配 1.3.1 ABI：`RKLLMParam`（新增 `ignore_eos_token`、删除 `img_*`）、
  `RKLLMInferParam`（新增 `sampling_params` / `max_new_tokens`）、
  `RKLLMMultiModalInput`（image/video/audio 嵌套结构，48→192 字节）。
- 内核 rknpu **0.9.8** ≥ 1.3.1 runtime 要求的最低 **0.9.7**，不需要换内核。
- 现有 1.2.3 toolkit 转的 8B 模型预期仍可加载（runtime 向后兼容）；上板后可用
  `sudo python3 /opt/AiModel/rkllm/rkllm_probe.py <model.rkllm>` 验证。
- 回滚：
  ```bash
  sudo systemctl stop rkllm rkllm-openai 2>/dev/null || true
  sudo cp -a /opt/AiModel/rkllm/server/lib/librkllmrt.so.1.2.3.bak /opt/AiModel/rkllm/server/lib/librkllmrt.so
  sudo cp -a /opt/AiModel/rkllm/librkllmrt.so.1.2.3.bak /opt/AiModel/rkllm/librkllmrt.so
  sudo cp -a /opt/AiModel/rkllm/server/flask_server.py.1.2.3.bak /opt/AiModel/rkllm/server/flask_server.py
  sudo cp -a /opt/AiModel/rkllm/rkllm_probe.py.1.2.3.bak /opt/AiModel/rkllm/rkllm_probe.py
  sudo cp -a /opt/AiModel/rkllm/server/gradio_server.py.1.2.3.bak /opt/AiModel/rkllm/server/gradio_server.py
  sudo systemctl start rkllm
  ```
- `rkllm.service` / `rkllm-openai.service` 仍默认 disable，不会开机自动加载 8.7 GiB 模型。
