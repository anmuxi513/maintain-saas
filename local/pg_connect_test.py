# -*- coding: utf-8 -*-
import psycopg2
try:
    conn = psycopg2.connect(
        host="127.0.0.1", port=5432, dbname="maintain",
        user="maintain", password="maintain123", connect_timeout=10,
    )
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM tenants")
    print("CONNECT OK, tenants =", cur.fetchone()[0])
    conn.close()
except Exception as e:
    print("CONNECT FAIL:", type(e).__name__, str(e)[:300])
