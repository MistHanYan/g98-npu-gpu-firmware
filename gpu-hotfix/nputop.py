#!/usr/bin/env python3
"""nputop — RK3588 控制台监控：CPU / NPU / 内存 / 温度 / rkllm 服务。

用法:
    nputop              # 1 秒刷新
    nputop -n 5         # 每 5 秒
    nputop --once       # 只打一帧（适合塞进 cron 或日志）
    sudo nputop         # 额外显示 NPU 三核明细 (debugfs)
"""
import argparse
import os
import re
import subprocess
import sys
import time

SYS = os.getenv("NPUTOP_SYSFS", "/sys")
NPU_DF = f"{SYS}/class/devfreq/fdab0000.npu"
DMC_DF = f"{SYS}/class/devfreq/dmc"
GPU_DF = f"{SYS}/class/devfreq/fb000000.gpu"
RKDBG = "/sys/kernel/debug/rknpu"

CLR = {
    "reset": "\033[0m", "bold": "\033[1m", "dim": "\033[2m",
    "green": "\033[32m", "yellow": "\033[33m", "red": "\033[31m",
    "cyan": "\033[36m", "mag": "\033[35m", "blue": "\033[34m",
}


_FORCE = os.getenv("NPUTOP_COLOR") == "1"
_NOCLR = bool(os.getenv("NO_COLOR"))


def _color_on():
    return (sys.stdout.isatty() or _FORCE) and not _NOCLR


def c(text, *keys):
    # 未知样式名降级为无色，绝不抛异常（"bold cyan" 当成一个键传过，tty 下崩过）
    if not _color_on():
        return text
    seq = [CLR[p] for k in keys for p in k.split() if p in CLR]
    return "".join(seq) + text + CLR["reset"] if seq else text


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def bar(pct, width=24):
    if pct is None:
        return c(" " * width, "dim")
    pct = max(0.0, min(100.0, pct))
    fill = int(round(pct / 100 * width))
    col = "green" if pct < 60 else "yellow" if pct < 85 else "red"
    return c("█" * fill, col) + c("░" * (width - fill), "dim")


def pct_color(p):
    col = "green" if p < 60 else "yellow" if p < 85 else "red"
    return c(f"{p:5.1f}%", col)


class Cpu:
    def __init__(self):
        self.prev = self._snap()

    @staticmethod
    def _snap():
        out = {}
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu"):
                    p = line.split()
                    out[p[0]] = [int(x) for x in p[1:]]
        return out

    def tick(self):
        cur = self._snap()
        res = {}
        for k, v in cur.items():
            pv = self.prev.get(k)
            if not pv:
                continue
            delta = [b - a for a, b in zip(pv, v)]
            idle = delta[3] + (delta[4] if len(delta) > 4 else 0)
            tot = sum(delta) or 1
            res[k] = 100.0 * (tot - idle) / tot
        self.prev = cur
        return res


class Spark:
    def __init__(self, n=28):
        self.n = n
        self.data = []

    def add(self, v):
        if v is not None:
            self.data.append(v)
            self.data = self.data[-self.n:]
        return self

    def draw(self):
        blocks = "▁▂▃▄▅▆▇█"
        if not self.data:
            return ""
        return "".join(blocks[min(7, int(v / 100 * 8))] for v in self.data)


def meminfo():
    d = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            d[k] = int(v.strip().split()[0])  # KiB
    total = d.get("MemTotal", 0)
    avail = d.get("MemAvailable", 0)
    used = total - avail
    return total / 1048576.0, used / 1048576.0, avail / 1048576.0, \
        (100.0 * used / total if total else 0), \
        d.get("SwapTotal", 0) / 1048576.0, d.get("SwapFree", 0) / 1048576.0


def npu_cores():
    txt = read(f"{RKDBG}/load")
    if not txt:
        return None
    out = re.findall(r"Core(\d+)\s*:\s*([0-9]+)\s*%", txt)
    return [(f"Core{n}", float(v)) for n, v in out] or None


def temps():
    res = {}
    base = f"{SYS}/class/thermal"
    try:
        zones = sorted(os.listdir(base))
    except OSError:
        return res
    for z in zones:
        t = read(f"{base}/{z}/type")
        v = read(f"{base}/{z}/temp")
        if t and v:
            try:
                res[t] = float(v) / 1000.0
            except ValueError:
                pass
    return res


def rkllm_state():
    try:
        out = subprocess.run(["systemctl", "show", "rkllm",
                              "-p", "ActiveState", "-p", "MemoryCurrent"],
                             capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return "unknown", None
    st, mem = "unknown", None
    for line in out.splitlines():
        if line.startswith("ActiveState="):
            st = line.split("=", 1)[1]
        elif line.startswith("MemoryCurrent="):
            v = line.split("=", 1)[1]
            if v.isdigit():
                mem = int(v) / 1073741824.0
    return st, mem


def loadavg():
    try:
        return os.getloadavg()
    except OSError:
        return (0, 0, 0)


def gpu_line():
    """GPU 这一行必须永远有东西：分不清"驱动没加载"和"加载了但没有负载接口"
    就会让人以为 GPU 不存在（v4 上就是这么被误判的）。"""
    if not os.path.isdir(GPU_DF):
        return c("GPU 驱动未加载（modprobe mali 试试；ls /sys/class/devfreq 里"
                 "没有 fb000000.gpu 就是没起来）", "red")
    load = as_float(read(f"{GPU_DF}/load"))
    mhz = as_mhz(read(f"{GPU_DF}/cur_freq"))
    mx = as_mhz(read(f"{GPU_DF}/max_freq"))
    gov = read(f"{GPU_DF}/governor")
    if load is not None:
        s = f"GPU {bar(load, 10)}{load:3.0f}%"
        if mhz:
            s += f"  {mhz:.0f}" + (f"/{mx:.0f}MHz" if mx else "MHz")
        return s
    if mhz:
        return ("GPU " + f"{mhz:.0f}" + (f"/{mx:.0f}" if mx else "") + "MHz " +
                c("（该内核没暴露 load，只能看频率）", "dim") +
                (f" gov={gov}" if gov else ""))
    return c("GPU 节点在但读不到频率", "yellow")


def frame(cpu, sp_npu, sp_cpu, once):
    W = 78
    cpus = cpu.tick()
    total = cpus.get("cpu", 0.0)
    per = [(k, v) for k, v in cpus.items() if k != "cpu"]

    npu_all = as_float(read(f"{NPU_DF}/load"))
    cores = npu_cores() if os.geteuid() == 0 else None
    if npu_all is None and cores:
        # devfreq 的 load 读不出来时，用三核均值代替
        npu_all = sum(v for _, v in cores) / len(cores)
    npu_mhz = as_mhz(read(f"{RKDBG}/freq") or read(f"{NPU_DF}/cur_freq"))
    dmc_mhz = as_mhz(read(f"{DMC_DF}/cur_freq"))
    gpu_txt = gpu_line()

    tm, used, avail, mp, stot, sfree = meminfo()
    tv = temps()
    st, rmem = rkllm_state()
    la = loadavg()

    sp_npu.add(npu_all if npu_all is not None else
               (sum(x[1] for x in cores) / len(cores) if cores else 0))
    sp_cpu.add(total)

    freqs = []
    cpdir = f"{SYS}/devices/system/cpu/cpufreq"
    if os.path.isdir(cpdir):
        for pol in sorted(os.listdir(cpdir)):
            f = as_float(read(f"{cpdir}/{pol}/scaling_cur_freq"))
            if f:
                freqs.append(f"{pol.replace('policy', 'p')} {f/1000:.0f}MHz")

    lines = [c("─" * W, "dim")]
    up_s = int(float(read("/proc/uptime").split()[0])) if read("/proc/uptime") else 0
    lines.append(f"{c(os.uname().nodename, 'bold cyan')}  {os.uname().release}  "
                 f"up {up_s // 3600}h{(up_s % 3600) // 60}m  "
                 f"load {la[0]:.2f} {la[1]:.2f} {la[2]:.2f}")
    lines.append("")

    lines.append(f"CPU  {bar(total)} {pct_color(total)}  {' '.join(freqs)}")
    lines.append("     " + "  ".join(f"{k[3:]}:{v:4.0f}%" for k, v in per))
    lines.append("     " + c(sp_cpu.draw(), "blue"))
    lines.append("")

    npu_head = f"NPU  {bar(npu_all)} " + ("   n/a " if npu_all is None else pct_color(npu_all))
    if npu_mhz:
        npu_head += f"  clk {npu_mhz:.0f} MHz"
    lines.append(npu_head)
    if cores:
        lines.append("     " + "  ".join(f"{n}:{bar(v, 10)}{v:3.0f}%" for n, v in cores))
    else:
        lines.append(c("     (sudo 运行可看三核明细)", "dim"))
    lines.append("     " + c(sp_npu.draw(), "mag"))
    lines.append("")

    lines.append(f"MEM  {bar(mp)} {pct_color(mp)}  used {used:.1f}/{tm:.0f} GiB  "
                 f"avail " + c(f"{avail:.1f} GiB", "yellow" if avail < 3 else "green"))
    if stot:
        lines.append(f"     swap used {stot - sfree:.1f}/{stot:.1f} GiB")
    lines.append(f"rkllm {c(st, 'green' if st == 'active' else 'red')}"
                 + (f"  RSS {rmem:.1f} GiB" if rmem else ""))
    lines.append("")

    lines.append("TEMP " + "  ".join(f"{k.replace('-thermal', '')} {v:.0f}°C"
                                      for k, v in tv.items()))
    extra = []
    if dmc_mhz:
        extra.append(f"DDR {dmc_mhz:.0f}MHz")
    extra.append(gpu_txt)
    if extra:
        lines.append("其它 " + "  ".join(extra))
    lines.append(c("─" * W, "dim"))
    return "\n".join(lines)


def as_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def as_mhz(hz):
    v = as_float(hz)
    return v / 1e6 if v else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", "--interval", type=float, default=1.0)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    cpu = Cpu()
    cpu.tick()          # 首帧差值接近 0，先丢弃，否则 CPU 会假显示 100%
    time.sleep(0.4)
    sp_npu, sp_cpu = Spark(), Spark()
    if a.once:
        print(frame(cpu, sp_npu, sp_cpu, True))
        return
    try:
        while True:
            out = frame(cpu, sp_npu, sp_cpu, False)
            sys.stdout.write("\033[H\033[2J" if sys.stdout.isatty() else "")
            sys.stdout.write(out + "\n")
            sys.stdout.flush()
            time.sleep(a.interval)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
