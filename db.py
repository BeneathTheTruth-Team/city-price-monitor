"""
数据库连接工具：统一创建 pymysql 连接，返回字典形式的游标结果。

用法：
    from db import get_conn
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT ...", (...))
        rows = cur.fetchall()
    # with 块结束自动 commit / close
"""
import pymysql

from config import mysql_conn_kwargs


def get_conn(with_db=True):
    """创建并返回一个 pymysql 连接。

    with_db=False 时不指定数据库，用于 init_db.py 中“先建库再建表”的场景。
    """
    return pymysql.connect(
        cursorclass=pymysql.cursors.DictCursor,
        **mysql_conn_kwargs(with_db=with_db),
    )
