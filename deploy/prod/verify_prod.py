# -*- coding: utf-8 -*-
"""生产环境一键体检（maintain-ubuntu）。

用法（在仓库根目录）：
    python deploy/prod/verify_prod.py            # 全量（含真实提问，local + deepseek）
    python deploy/prod/verify_prod.py --quick     # 快速（不起 LLM 调用，仅服务/变量/连通性）

退出码：0 = 全部通过；1 = 有失败项。
检查项：
  ① 容器与 5 个端口（8090/8001/5432/6333/11434）
  ② 后端进程环境变量（OLLAMA_HOST / LLM_MODEL / QDRANT_URL / DB_URL / CODER_* 是否齐全）
  ③ 容器 → 宿主 Ollama 连通性 + 模型清单
  ④ 经 nginx 的 /health 与租户接口
  ⑤ 真实提问：local 与 deepseek 各一次，断言金额非空（--quick 跳过）
"""
import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request

# Windows 控制台默认 GBK：回答里含 ㎡/m² 等字符时 print 会抛 UnicodeEncodeError，
# 导致"体检项被误判为 FAIL"。强制 UTF-8 + 容错替换。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HOST = "127.0.0.1"
LAN = "192.168.203.192"
RESULT = []


def sh(args, timeout=60):
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout or b"").decode("utf-8", "ignore") + (p.stderr or b"").decode("utf-8", "ignore")
    except Exception as e:
        return 1, f"{type(e).__name__}: {e}"


def check(ok, label, detail=""):
    RESULT.append((bool(ok), label))
    print(("  [OK]   " if ok else "  [FAIL] ") + label + ("" if ok else f"   <- {str(detail)[:200]}"))
    return bool(ok)


def http_json(url, body=None, timeout=300):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


PROBE_ENV = r'''
import glob
found = False
for p in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        if "uvicorn" in open(p, "rb").read().decode(errors="ignore"):
            pid = p.split("/")[2]
            env = dict(kv.split("=", 1) for kv in open("/proc/%s/environ" % pid, "rb").read().decode(errors="ignore").split("\0") if "=" in kv)
            print("PID", pid)
            for k in ("OLLAMA_HOST","LLM_MODEL","EMBED_MODEL","QDRANT_URL","DB_URL","CODER_ENABLED","CODER_API_BASE","CODER_API_KEY","CODER_MODEL"):
                v = env.get(k, "")
                if k == "CODER_API_KEY":
                    v = (v[:8] + "...") if v else ""
                print("%s=%s" % (k, v))
            found = True
            break
    except Exception:
        pass
if not found:
    print("NO_BACKEND")
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="跳过真实提问（不起 LLM 调用）")
    ap.add_argument("--lan", default=LAN)
    a = ap.parse_args()

    print("=" * 88)
    print("① 容器与端口")
    print("=" * 88)
    rc, out = sh(["docker", "ps", "--filter", "name=maintain-ubuntu", "--format", "{{.Status}}"])
    check(rc == 0 and "Up" in out, f"容器 maintain-ubuntu 运行中（{out.strip()}）", out)
    ports = {}
    for p in (8090, 8001, 5432, 6333, 11434):
        rc, out = sh(["powershell", "-Command", f"(Test-NetConnection -ComputerName {HOST} -Port {p} -InformationLevel Quiet -WarningAction SilentlyContinue) 2>$null"])
        ok = "True" in out
        ports[p] = ok
        check(ok, f"端口 {p} 监听中", out)

    print("=" * 88)
    print("② 后端环境变量（来自 /opt/maintain/env.prod，读的是后端进程实际环境）")
    print("=" * 88)
    rc, out = sh(["docker", "exec", "maintain-ubuntu", "sh", "-c",
                  "pid=$(pgrep -f '[u]vicorn app.main' | head -1); "
                  "tr '\\0' '\\n' < /proc/$pid/environ | "
                  "grep -E '^(OLLAMA_HOST|LLM_MODEL|EMBED_MODEL|QDRANT_URL|DB_URL|CODER_[A-Z_]*)='"], timeout=60)
    if not out.strip():
        # 退化为直接读 env 文件（后端可能未运行）
        rc, out = sh(["docker", "exec", "maintain-ubuntu", "sh", "-c",
                      "grep -E '^(OLLAMA_HOST|LLM_MODEL|EMBED_MODEL|QDRANT_URL|DB_URL|CODER_)' /opt/maintain/env.prod"], timeout=60)
        print("  （注意：后端未运行，改读 env.prod 文件）")
    envs = dict(re.findall(r"^([A-Z_]+)=(.*)$", out, re.M))
    for k in ("OLLAMA_HOST", "LLM_MODEL", "QDRANT_URL", "DB_URL", "CODER_ENABLED", "CODER_API_KEY"):
        v = envs.get(k, "")
        shown = (v[:8] + "...") if (k == "CODER_API_KEY" and v) else (v or "(空)")
        check(bool(v), f"环境变量 {k} = {shown}", out[:200])

    # ---- 密钥治理（2026-09-15）：密钥独立成文件 + 权限 600 + env.prod 不含明文 ----
    rc, out = sh(["docker", "exec", "maintain-ubuntu", "sh", "-c",
                  "ls -l /opt/maintain/secret.env /opt/maintain/env.prod 2>&1"], timeout=60)
    check("secret.env" in out and "-rw-------" in out,
          "密钥文件 /opt/maintain/secret.env 存在且权限 600", out)
    rc, out2 = sh(["docker", "exec", "maintain-ubuntu", "sh", "-c",
                   "grep -cE '^CODER_API_KEY=sk-' /opt/maintain/env.prod || true"], timeout=60)
    check(out2.strip() == "0", "env.prod 不含明文密钥（部署时外部注入）", out2)

    print("=" * 88)
    print("③ 宿主 Ollama 与容器连通性")
    print("=" * 88)
    try:
        tags = http_json("http://127.0.0.1:11434/api/tags", timeout=10)
        names = [m["name"] for m in tags.get("models", [])]
        check(len(names) > 0, f"宿主 Ollama 可用，模型: {', '.join(names)}", names)
    except Exception as e:
        check(False, "宿主 Ollama 可用", e)
    rc, out = sh(["docker", "exec", "maintain-ubuntu", "sh", "-c",
                  'curl -s --max-time 5 "http://host.docker.internal:11434/api/tags" | head -c 120'], timeout=60)
    check(rc == 0 and "models" in out, "容器 → 宿主 Ollama 可达", out)

    print("=" * 88)
    print("④ 经 nginx 的接口（浏览器实际路径；注意 nginx 只反代 /api/，/health 在 8001）")
    print("=" * 88)
    try:
        h = http_json("http://127.0.0.1:8001/health", timeout=15)
        check(h.get("status") == "ok", f"后端直连 8001/health → {h}", h)
    except Exception as e:
        check(False, "后端直连 8001/health", e)
    try:
        t = http_json(f"http://{a.lan}:8090/api/v1/auth/tenants", timeout=20)
        check(len(t) > 0, f"经 nginx 的 /api 反代可用（租户 {len(t)} 个）", t)
    except Exception as e:
        check(False, "经 nginx 的 /api 反代", e)

    if a.quick:
        print("（--quick：跳过 ⑤ 真实提问）")
    else:
        print("=" * 88)
        print("⑤ 真实提问（本地模型 / DeepSeek，金额必须非空）")
        print("=" * 88)
        q = "沥青路面坑槽，面积约40平方米，费用？"
        for provider in ("local", "deepseek"):
            t0 = time.time()
            try:
                d = http_json(f"http://{a.lan}:8090/api/v1/ask",
                              {"tenant_id": "ysdlyh", "query": q, "mode": "full", "llm_provider": provider},
                              timeout=600)
                amount = d.get("price_amount") or ""
                check("4940" in amount, f"{provider} → level={d.get('level')} "
                                        f"{round(time.time()-t0,1)}s 金额={amount}", amount)
            except Exception as e:
                check(False, f"{provider} 提问", e)

    failed = [lbl for ok, lbl in RESULT if not ok]
    print("=" * 88)
    print(f"合计 {len(RESULT)} 项，通过 {len(RESULT)-len(failed)} 项" +
          (f"，失败：{'；'.join(failed)}" if failed else "，全部通过 ✅"))
    print("=" * 88)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
