# -*- coding: utf-8 -*-
"""Migrate tenants from SQLite to PostgreSQL (keep id-ish data, preserve created_at)"""
import sqlite3
import psycopg2

sq = sqlite3.connect("/opt/maintain/maintain-saas/data/maintain.db")
sq.row_factory = sqlite3.Row
pg = psycopg2.connect("postgresql://maintain:maintain123@127.0.0.1:5432/maintain")
pg.autocommit = True
cur = pg.cursor()

n = 0
for r in sq.execute("SELECT * FROM tenants"):
    cur.execute(
        """INSERT INTO tenants (name, code, collection, status, created_at)
           VALUES (%s, %s, %s, %s, %s) ON CONFLICT (code) DO NOTHING""",
        (r["name"], r["code"], r["collection"], r["status"], r["created_at"]),
    )
    n += 1
print("migrated tenants:", n)

# verify
cur.execute("SELECT id, name, code, collection FROM tenants ORDER BY id")
for row in cur.fetchall():
    print("  ", row)
sq.close()
pg.close()
