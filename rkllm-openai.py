#!/usr/bin/env python3
"""rkllm-openai — 把 RKLLM 的 /rkllm_chat 包装成 OpenAI 兼容接口。

只做协议转换，不加载模型（模型仍在 rkllm.service / flask_server.py 里），
所以它只多占几十 MB，不会再来一份 8.7 GiB。

    base_url = http://<设备IP>:8090/v1
    api_key  = 随便填（除非设了 PROXY_TOKEN）

对照实测过的后端行为做了三件必要的事：
  1) 后端只处理 messages[0]，带 system 打头会直接返回空 choices
     → 这里把 system / 历史轮全部折进一条 user 文本再发过去
  2) 后端 stream 返回的是裸 JSON 行（没有 "data: " 前缀），不是标准 SSE
     → 这里重写成 OpenAI 期望的 data: {...}\\n\\n 并以 data: [DONE] 收尾
  3) 后端是单实例串行锁，忙时 503
     → 这里排队串行转发，把 503 转成客户端看不见的等待；排队超时才回 429
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BACKEND = os.getenv("RKLLM_BACKEND", "http://127.0.0.1:8080/rkllm_chat")
LISTEN_HOST = os.getenv("LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.getenv("LISTEN_PORT", "8090"))
MODEL_NAME = os.getenv("MODEL_NAME", "qwen3-8b-abliterated")
TOKEN = os.getenv("PROXY_TOKEN", "")
QUEUE_TIMEOUT = float(os.getenv("QUEUE_TIMEOUT", "600"))
REQ_TIMEOUT = float(os.getenv("REQ_TIMEOUT", "900"))

_lock = threading.Lock()      # 后端单实例，这里强制串行
_stats = {"ok": 0, "err": 0, "busy": 0}
_slock = threading.Lock()


def post_backend(payload, want_stream):
    """转发给后端。want_stream=True 时返回逐块字符的生成器。"""
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        BACKEND, data=data, method="POST",
        headers={"Content-Type": "application/json"})
    resp = urllib.request.urlopen(req, timeout=REQ_TIMEOUT)
    if not want_stream:
        with resp:
            return json.loads(resp.read().decode())
    return resp


def send_with_retry(payload, want_stream, budget=None, pause=5.0):
    """后端是单实例锁，忙时 503；客户端断开后它的推理线程还会跑一阵，
    所以这里等到预算时间内放弃，而不是马上把 503 丢给客户端。"""
    deadline = time.time() + (budget if budget is not None else QUEUE_TIMEOUT)
    last = None
    while time.time() < deadline:
        try:
            return post_backend(payload, want_stream)
        except urllib.error.HTTPError as e:
            last = e
            if e.code != 503:
                raise
            with _slock:
                _stats["busy"] += 1
            time.sleep(pause)
    raise last


def est_tokens(text):
    """上下文预算估算（无分词器时的保守近似）。
    本机实测真 Qwen3 分词器：中文长文 1394 字符 = 862 token（1.62），
    整句重复材料 9000 字符 = 3970 token（2.27），取 2.2 使这两类都不误杀；
    纯中文散文实际只有 1.62，会被低估——那类越界由下面的"空返回检测"兜底。"""
    cjk = len(re.findall(r"[一-鿿　-〿＀-￯]", text))
    rest = len(text) - cjk
    return int(cjk / 2.2 + rest / 3.5) + 16        # +16 为 chat 模板开销


# 真上限 4096；留 3% 余量避免边界误杀，边界外由"空返回检测"兜底
MAX_PROMPT_TOKENS = int(os.getenv("MAX_PROMPT_TOKENS", "4200"))


def fold_messages(messages):
    """把 OpenAI 的 messages 折成一段纯文本（后端只吃一条 user）。"""
    sysparts, turns, last_user = [], [], None
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content") or ""
        if isinstance(content, list):          # 多模态数组，取文本部分
            content = "".join(
                p.get("text", "") for p in content
                if isinstance(p, dict) and p.get("type") == "text")
        if role == "system":
            sysparts.append(content)
        elif role == "user":
            if last_user is not None:
                turns.append(("用户", last_user))
            last_user = content
        elif role == "assistant":
            if last_user is not None:
                turns.append(("用户", last_user))
                last_user = None
            if content:
                turns.append(("助手", content))
        elif role == "tool":
            turns.append(("工具返回", content))
    if last_user is not None:
        question = last_user
    elif turns:
        question = turns.pop()[1]
    else:
        question = ""

    out = []
    if sysparts:
        out.append("以下是人设与要求：\n" + "\n".join(sysparts))
    if turns:
        hist = "\n".join(f"{r}: {t}" for r, t in turns)
        out.append("以下是对话历史，请接着回答：\n" + hist)
    out.append(question)
    return "\n\n".join(x for x in out if x)


def chunk(cid, created, delta, finish=None):
    return {"id": cid, "object": "chat.completion.chunk", "created": created,
            "model": MODEL_NAME,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def completion(cid, created, text, prompt):
    pc = max(1, len(prompt) // 2)
    oc = max(1, len(text) // 2)
    return {"id": cid, "object": "chat.completion", "created": created,
            "model": MODEL_NAME,
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": text},
                         "logprobs": None, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": pc, "completion_tokens": oc,
                      "total_tokens": pc + oc}}


class H(BaseHTTPRequestHandler):
    server_version = "rkllm-openai/1.0"

    def log_message(self, fmt, *a):
        if os.getenv("VERBOSE"):
            super().log_message(fmt, *a)

    def _send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(
            obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        if not TOKEN:
            return True
        return self.headers.get("Authorization", "").replace("Bearer ", "") == TOKEN

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/v1/models", "/models"):
            return self._send(200, {
                "object": "list",
                "data": [{"id": MODEL_NAME, "object": "model",
                          "created": int(time.time()), "owned_by": "rk3588-npu"}]})
        if p in ("/health", "/v1/health"):
            import socket
            from urllib.parse import urlparse
            u = urlparse(BACKEND)
            ok, err = False, ""
            try:
                with socket.create_connection((u.hostname, u.port or 80), 3):
                    ok = True
            except Exception as e:
                err = str(e)
            return self._send(200, {"backend": "up" if ok else "down",
                                    "model": MODEL_NAME, "stats": _stats,
                                    **({} if ok else {"error": err})})
        return self._send(404, {"error": {"message": f"no route {p}"}})

    def do_POST(self):
        p = self.path.split("?")[0]
        if p not in ("/v1/chat/completions", "/chat/completions"):
            return self._send(404, {"error": {"message": f"no route {p}"}})
        if not self._authed():
            return self._send(401, {"error": {"message": "bad key",
                                              "type": "auth_error"}})
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode() or "{}")
            messages = req["messages"]
        except Exception as e:
            return self._send(400, {"error": {"message": f"bad request: {e}"}})

        tools = req.get("tools") or None
        if tools and not os.getenv("ALLOW_TOOLS"):
            # 后端没有任何 tool_call 解析：它只把内容塞进 message.content，
            # 模型吐出的调用标记会变成裸文本。放行只会让调用方以为"成功但没动作"，
            # 所以默认明确拒绝；ALLOW_TOOLS=1 可强行放行做实验。
            return self._send(400, {"error": {
                "message": "该模型/后端不支持 function calling：flask_server 不解析 "
                           "tool_call，工具调用只会以纯文本出现在 content 里。"
                           "请关掉 tools（把工具说明写进 system 走文本协议），"
                           "或设 ALLOW_TOOLS=1 强行放行。",
                "type": "unsupported_feature",
                "tools_count": len(tools)}})
        # 工具 schema 也是要进 prompt 的，之前只数 messages 会严重低估，
        # 结果就是请求顺利通过、后端超出 4096 后回 200+空 choices。
        tools_txt = json.dumps(tools, ensure_ascii=False) if tools else ""
        prompt = fold_messages(messages)
        est = est_tokens(prompt + tools_txt)
        if est > MAX_PROMPT_TOKENS:
            detail = f"（其中工具定义约 {est_tokens(tools_txt)} token）" if tools else ""
            return self._send(413, {"error": {
                "message": f"prompt 约 {est} token{detail}，超出本模型 4096 上下文上限"
                           f"（含输出预算后允许约 {MAX_PROMPT_TOKENS}）。"
                           f"精简工具列表/压缩历史，或改用更大 max_context 转换的模型。",
                "type": "context_length_exceeded",
                "estimated_prompt_tokens": est,
                "tools_tokens": est_tokens(tools_txt) if tools else 0}})
        # 后端在带 tools 时会自己取 system 消息当 system_prompt（且 skip assistant），
        # 所以这种请求要单独留一条 system，别全折进 user。
        payload = {"messages": [{"role": "user", "content": prompt}],
                   "enable_thinking": bool(req.get("enable_thinking", False))}
        if tools:
            payload["tools"] = tools
            sys_txt = "\n".join(m.get("content") or "" for m in messages
                                if m.get("role") == "system").strip()
            if sys_txt:
                payload["messages"] = [{"role": "system", "content": sys_txt},
                                       {"role": "user", "content": prompt}]
        cid = f"chatcmpl-{int(time.time()*1000)}"
        created = int(time.time())

        if req.get("stream"):
            payload["stream"] = True
            return self._stream(cid, created, payload)

        if not _lock.acquire(timeout=QUEUE_TIMEOUT):
            with _slock:
                _stats["busy"] += 1
            return self._send(429, {"error": {"message": "NPU busy",
                                             "type": "rate_limit"}})
        try:
            r = send_with_retry(payload, False)
            ch = (r.get("choices") or [{}])[0]
            text = ((ch.get("message") or {}).get("content")) or ""
            with _slock:
                _stats["ok"] += 1
            if not text:
                return self._send(502, {"error": {
                    "message": "后端返回空内容（多为超出 4096 上下文或推理异常）",
                    "estimated_prompt_tokens": est}})
            return self._send(200, completion(cid, created, text, prompt))
        except urllib.error.HTTPError as e:
            with _slock:
                _stats["err"] += 1
            return self._send(502, {"error": {
                "message": f"backend HTTP {e.code}",
                "detail": e.read()[:300].decode("utf-8", "replace")}})
        except Exception as e:
            with _slock:
                _stats["err"] += 1
            return self._send(502, {"error": {"message": str(e)}})
        finally:
            _lock.release()

    def _stream(self, cid, created, payload):
        if not _lock.acquire(timeout=QUEUE_TIMEOUT):
            with _slock:
                _stats["busy"] += 1
            return self._send(429, {"error": {"message": "NPU busy"}})
        resp = None
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            resp = send_with_retry(payload, True)
            buf = b""
            seen = 0          # 已转发过的 delta 条数
            chars = 0         # 已转发的字符数（供排错看）
            done = False      # 收到 finish_reason 就停
            while not done:
                b = resp.read(4096)
                if not b:
                    break
                buf += b
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line.decode())
                    except json.JSONDecodeError:
                        continue
                    # 后端每个 chunk 里装的是"累计至今的全部 delta"（choices 从不清空），
                    # 所以只补发新增的部分；若哪天后端改成单条，也照样兼容。
                    chs = obj.get("choices", [])
                    if len(chs) <= seen:
                        continue
                    piece = "".join(
                        (c.get("delta") or {}).get("content") or ""
                        for c in chs[seen:])
                    finish = chs[-1].get("finish_reason")
                    seen = len(chs)
                    if piece:
                        chars += len(piece)
                    out = chunk(cid, created,
                                {"content": piece} if piece else {}, finish)
                    self.wfile.write(
                        f"data: {json.dumps(out, ensure_ascii=False)}\n\n"
                        .encode())
                    self.wfile.flush()
                    if finish:
                        done = True
                        break
            if chars == 0:
                # 流式路径以前会安静地发一帧 stop+[DONE]，客户端只能报
                # "模型未生成可用回答"（llm/empty-completion），排查无线索。
                err = chunk(cid, created, {}, None)
                err["error"] = {
                    "message": "后端未产出任何内容（多为超出 4096 上下文或推理异常）",
                    "type": "empty_completion",
                    "estimated_prompt_tokens": est_tokens(
                        json.dumps(payload.get("messages", ""), ensure_ascii=False)
                    )}
                self.wfile.write(
                    f"data: {json.dumps(err, ensure_ascii=False)}\n\n".encode())
            elif not done:
                # 后端不保证发 finish_reason，这里补一帧，否则严格的客户端等不到结束标记
                out = chunk(cid, created, {}, "stop")
                self.wfile.write(
                    f"data: {json.dumps(out, ensure_ascii=False)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            with _slock:
                _stats["ok"] += 1
        except Exception as e:
            with _slock:
                _stats["err"] += 1
            try:
                self.wfile.write(
                    f"data: {json.dumps({'error': {'message': str(e)}})}\n\n"
                    .encode())
                self.wfile.write(b"data: [DONE]\n\n")
            except Exception:
                pass
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass
            _lock.release()


def main():
    print(f"rkllm-openai 监听 {LISTEN_HOST}:{LISTEN_PORT}  ->  {BACKEND}")
    print(f"model 名: {MODEL_NAME}   鉴权: {'开启' if TOKEN else '关闭'}")
    ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), H).serve_forever()


if __name__ == "__main__":
    main()
