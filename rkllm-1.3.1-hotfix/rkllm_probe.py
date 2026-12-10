#!/usr/bin/env python3
"""RKLLM 初始化自检 — 只测「运行时能否拿到 NPU 并把权重映射进去」这一段。

用法:
    sudo python3 rkllm_probe.py [模型路径]
    RKLLM_LIB=/path/librkllmrt.so RKLLM_MODEL=/path/x.rkllm python3 rkllm_probe.py

结构体取自厂商镜像自带的 /opt/roceos-ai/server.py（同一 librkllmrt 1.3.1）。
"""
import ctypes
import glob
import os
import subprocess
import sys
import time
from ctypes import (c_bool, c_char_p, c_float, c_int, c_int8, c_int32, c_uint8,
                    c_uint32, c_void_p, POINTER, Structure)

LIB_CANDIDATES = [
    os.getenv("RKLLM_LIB", ""),
    "/opt/AiModel/rkllm/server/lib/librkllmrt.so",
    "/opt/AiModel/rkllm/librkllmrt.so",
    "/opt/roceos-ai/librkllmrt.so",
    "/usr/lib/librkllmrt.so",
    "/usr/local/lib/librkllmrt.so",
]

MODEL_DIRS = ["/opt/AiModel/rkllm", "/opt/AiModel", "/root", "/opt/roceos-ai"]


def find_lib():
    for p in LIB_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    hits = glob.glob("/opt/**/librkllmrt.so", recursive=True) + \
        glob.glob("/usr/**/librkllmrt.so", recursive=True)
    return hits[0] if hits else ""


def find_model():
    if len(sys.argv) > 1:
        return sys.argv[1]
    env = os.getenv("RKLLM_MODEL", "")
    if env:
        return env
    for d in MODEL_DIRS:
        hits = sorted(glob.glob(os.path.join(d, "*.rkllm")),
                      key=lambda p: -os.path.getsize(p))
        if hits:
            return hits[0]
    return ""


class RKLLMExtendParam(Structure):
    _fields_ = [("base_domain_id", c_int32), ("embed_flash", c_int8),
                ("enabled_cpus_num", c_int8), ("_pad1", c_uint8 * 2),
                ("enabled_cpus_mask", c_uint32), ("n_batch", c_uint8),
                ("use_cross_attn", c_int8), ("reserved", c_uint8 * 104)]


class RKLLMParam(Structure):
    _fields_ = [("model_path", c_char_p), ("max_context_len", c_int32),
                ("max_new_tokens", c_int32), ("top_k", c_int32), ("n_keep", c_int32),
                ("top_p", c_float), ("temperature", c_float),
                ("repeat_penalty", c_float), ("frequency_penalty", c_float),
                ("presence_penalty", c_float), ("mirostat", c_int32),
                ("mirostat_tau", c_float), ("mirostat_eta", c_float),
                ("skip_special_token", c_bool), ("ignore_eos_token", c_bool),
                ("is_async", c_bool),
                ("extend_param", RKLLMExtendParam)]


class RKLLMResultLastHiddenLayer(Structure):
    _fields_ = [("hidden_states", POINTER(c_float)), ("embd_size", c_int),
                ("num_tokens", c_int)]


class RKLLMResultLogits(Structure):
    _fields_ = [("logits", POINTER(c_float)), ("vocab_size", c_int),
                ("num_tokens", c_int)]


class RKLLMPerfStat(Structure):
    _fields_ = [("prefill_time_ms", c_float), ("prefill_tokens", c_int),
                ("generate_time_ms", c_float), ("generate_tokens", c_int),
                ("memory_usage_mb", c_float)]


class RKLLMResult(Structure):
    _fields_ = [("text", c_char_p), ("token_id", c_int32),
                ("last_hidden_layer", RKLLMResultLastHiddenLayer),
                ("logits", RKLLMResultLogits), ("perf", RKLLMPerfStat)]


CALLBACK_TYPE = ctypes.CFUNCTYPE(c_int, POINTER(RKLLMResult), c_void_p, c_int)


def cb(res, ud, flag):
    return 0


_CB = CALLBACK_TYPE(cb)   # 必须是模块级永久对象，被 GC 会 SIGILL


def sh(argv, tail=12):
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=20).stdout
        return "\n".join(out.strip().splitlines()[-tail:])
    except Exception as e:
        return f"<{e}>"


lib_path, model = find_lib(), find_model()
npu_ver = sh(["cat", "/sys/kernel/debug/rknpu/version"]) or "不可读(请用 sudo 运行)"
iova_log = sh(["dmesg"])
mem_avail = int([l for l in open("/proc/meminfo")
                 if l.startswith("MemAvailable")][0].split()[1]) // 1024

print(f"kernel      = {os.uname().release}")
print(f"rknpu       = {npu_ver}")
print(f"lib         = {lib_path or '未找到'}")
print(f"model       = {model or '未找到'}")
print(f"MemAvail    = {mem_avail} MiB")
for dev in ("/dev/rknpu", "/dev/dri/renderD128", "/dev/dri/renderD129"):
    print(f"  {dev}: {'存在' if os.path.exists(dev) else '无'}")

if not lib_path or not model:
    print("\n缺 lib 或模型。用法: sudo python3 rkllm_probe.py /path/to/model.rkllm")
    sys.exit(2)

print(f"模型大小    = {os.path.getsize(model)} B")

lib = ctypes.CDLL(lib_path)
lib.rkllm_createDefaultParam.restype = RKLLMParam
lib.rkllm_createDefaultParam.argtypes = []
lib.rkllm_init.argtypes = [POINTER(c_void_p), POINTER(RKLLMParam), CALLBACK_TYPE]
lib.rkllm_init.restype = c_int

param = lib.rkllm_createDefaultParam()
param.model_path = model.encode()
param.max_context_len = 4096
param.max_new_tokens = 64
param.top_k = 1
param.top_p = 0.9
param.temperature = 0.8
param.repeat_penalty = 1.1
param.skip_special_token = True
param.is_async = False
param.extend_param.base_domain_id = 0
param.extend_param.n_batch = 1

h = ctypes.c_void_p(None)
t0 = time.time()
ret = lib.rkllm_init(ctypes.byref(h), ctypes.byref(param), _CB)
dt = time.time() - t0
print(f"\nrkllm_init -> ret={ret}  handle={h.value}  ({dt:.1f}s)")
if ret != 0:
    print("--- 内核侧相关日志 ---")
    keys = ("rknpu", "iommu", "rknn", "iova", "oom", "allocation", "dma")
    lines = [l for l in iova_log.splitlines() if any(k in l.lower() for k in keys)]
    print("\n".join(lines[-14:]) if lines else "  (dmesg 无相关行或无权限)")
    print("\n结论: 初始化失败。若上面出现 'failed to allocate IOVA' 或 "
          "'dma map <size> fail'，是单次映射超过 IOVA 窗口(上限约2GB)，"
          "需要重转更小 max_context / 更少每核权重的模型，不是换内核。")
    sys.exit(1)
print("结论: 初始化成功，NPU 能映射这块模型。")
try:
    lib.rkllm_destroy(h)
except Exception:
    pass
