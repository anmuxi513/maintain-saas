# -*- coding: utf-8 -*-
"""下载 GitHub CLI (gh) Windows 便携版"""
import json
import os
import ssl
import urllib.request

ctx = ssl.create_default_context()
headers = {'User-Agent': 'Mozilla/5.0'}

# 1. 获取最新版本号
try:
    req = urllib.request.Request('https://api.github.com/repos/cli/cli/releases/latest', headers=headers)
    with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
        data = json.loads(r.read().decode())
    tag = data['tag_name']  # 如 v2.xx.x
    print('gh 最新版本:', tag)
    asset = next(a for a in data['assets'] if a['name'].endswith('windows_amd64.zip'))
    print('下载:', asset['name'], asset['size'] // 1048576, 'MB')
except Exception as e:
    print('版本查询失败:', repr(e))
    raise

url = asset['browser_download_url']
dest = r'C:\Users\cc\Desktop\CC\养护管理模型\local\scripts\research\gh.zip'

for attempt in range(1, 6):
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
            with open(dest, 'wb') as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
        print(f'下载完成: {os.path.getsize(dest) // 1048576} MB -> {dest}')
        break
    except Exception as e:
        print(f'[尝试{attempt}] 失败: {type(e).__name__} {str(e)[:60]}')
        if os.path.exists(dest):
            os.remove(dest)
        if attempt < 5:
            import time
            time.sleep(3)
