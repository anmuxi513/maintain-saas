#!/bin/bash
# 放行 Docker 网关网段连接 PostgreSQL（本地开发容器）
HBA=/etc/postgresql/14/main/pg_hba.conf
cp "$HBA" "$HBA.bak"
if ! grep -q "172.17.0.0/16" "$HBA"; then
  echo "host    all             all             172.17.0.0/16            scram-sha-256" >> "$HBA"
fi
if ! grep -q "0.0.0.0/0" "$HBA"; then
  echo "host    all             all             0.0.0.0/0               scram-sha-256" >> "$HBA"
fi
echo "=== pg_hba.conf 中的 host 规则（尾部）==="
grep -nE "172.17.0.0/16|0.0.0.0/0" "$HBA"
