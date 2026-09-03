#!/bin/bash
# 让 PostgreSQL 监听所有地址，便于宿主 DBeaver 经端口转发连接
CONF=/etc/postgresql/14/main/postgresql.conf
cp "$CONF" "$CONF.bak"
# 取消注释并改为 '*'（同时兼容已启用的形式）
sed -i "s/^#listen_addresses = 'localhost'/listen_addresses = '*'/" "$CONF"
sed -i "s/^listen_addresses = 'localhost'/listen_addresses = '*'/" "$CONF"
echo "=== listen_addresses 配置行 ==="
grep -n "listen_addresses" "$CONF" || echo "(未找到listen_addresses行，手动检查配置)"
