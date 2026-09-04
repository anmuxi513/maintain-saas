# -*- coding: utf-8 -*-
"""巡检风险表（bvr_t_risk）只读统计：供编码专家页面与统计页使用。
只读查询（psycopg2），表名固定、参数化过滤，不提供任何写能力。
"""
from app import db
import psycopg2.extras

RISK_TABLE = "bvr_t_risk"


def _q(sql, params=()):
    conn = db.get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(sql, params)
    rows = [dict(r) for r in cur.fetchall()]
    cur.close()
    return rows


def _empty_stats():
    return {"table": RISK_TABLE, "total": 0, "by_level": [], "by_road": [], "by_org": [],
            "by_city": [], "by_type": [], "daily": [], "note": "数据表未接入（如生产未导入巡检数据）"}


def stats() -> dict:
    """聚合统计：总量 / 等级 / 路段 / 机构 / 城市 / 近14日趋势 / 类型编码分布"""
    try:
        total = _q(f'SELECT count(*) AS n FROM "{RISK_TABLE}"')[0]["n"]
        by_level = _q(f'SELECT COALESCE(risk_level, -1) AS level, count(*) AS n FROM "{RISK_TABLE}" GROUP BY 1 ORDER BY 1')
        by_road = _q(f'SELECT COALESCE(NULLIF(road_name, \'\'), \'未知\') AS name, count(*) AS n '
                     f'FROM "{RISK_TABLE}" GROUP BY 1 ORDER BY 2 DESC LIMIT 10')
        by_org = _q(f'SELECT COALESCE(NULLIF(org_code, \'\'), \'未知\') AS name, count(*) AS n '
                    f'FROM "{RISK_TABLE}" GROUP BY 1 ORDER BY 2 DESC LIMIT 10')
        by_city = _q(f'SELECT COALESCE(NULLIF(city_code, \'\'), \'未知\') AS name, count(*) AS n '
                     f'FROM "{RISK_TABLE}" GROUP BY 1 ORDER BY 2 DESC LIMIT 10')
        by_type = _q(f'SELECT risk_type AS name, count(*) AS n FROM "{RISK_TABLE}" '
                     f'GROUP BY 1 ORDER BY 2 DESC LIMIT 10')
        daily = _q(f'SELECT to_char(crt_time, \'YYYY-MM-DD\') AS day, count(*) AS n '
                   f'FROM "{RISK_TABLE}" WHERE crt_time IS NOT NULL '
                   f'GROUP BY 1 ORDER BY 1 DESC LIMIT 14')
        daily.reverse()  # 升序利于趋势图
        return {"table": RISK_TABLE, "total": total, "by_level": by_level,
                "by_road": by_road, "by_org": by_org, "by_city": by_city,
                "by_type": by_type, "daily": daily}
    except Exception:
        return _empty_stats()


def points(level: int | None = None, limit: int = 200) -> list:
    """明细抽样：可过滤等级（1/2/3），返回精简字段（去掉大字段图片/geom 等）"""
    try:
        sql = (f'SELECT id, risk_type, risk_level, road_name, org_code, city_code, '
               f'longitude, latitude, to_char(crt_time, \'YYYY-MM-DD HH24:MI\') AS crt_time, '
               f'formatted_address FROM "{RISK_TABLE}"')
        params: list = []
        if level is not None:
            sql += " WHERE risk_level = %s"
            params.append(int(level))
        sql += " ORDER BY crt_time DESC NULLS LAST LIMIT %s"
        params.append(min(int(limit), 500))
        return _q(sql, params)
    except Exception:
        return []
