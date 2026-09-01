# -*- coding: utf-8 -*-
"""下载 Qdrant Windows 服务器二进制（带重试 + 断点续传式重下）"""
import urllib.request, ssl, os, time

url = 'https://github.com/qdrant/qdrant/releases/download/v1.19.0/qdrant-x86_64-pc-windows-msvc.zip'
dest = r'C:\Users\cc\Desktop\CC\养护管理模型\local\scripts\research\qdrant-server.zip'

ctx = ssl.create_default_context()
headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0'}

for attempt in range(1, 6):
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
            total = int(r.headers.get('Content-Length', 0))
            print(f"[尝试{attempt}] 开始下载 {total//1048576} MB...")
            with open(dest, 'wb') as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
        size = os.path.getsize(dest)
        print(f"完成: {size//1048576} MB")
        break
    except Exception as e:
        print(f"[尝试{attempt}] 失败: {type(e).__name__} {str(e)[:60]}")
        if os.path.exists(dest):
            os.remove(dest)  # 清掉半截文件
        if attempt < 5:
            time.sleep(3)
