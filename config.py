"""
配置文件：集中读取环境变量，供 app.py / init_db.py / db.py 使用。

所有敏感信息（数据库密码、SECRET_KEY）均从 .env 读取，
仓库中只保留 .env.example 作为模板，不提交真实 .env。
"""
import os

from dotenv import load_dotenv

# 在项目根目录的 .env 中读取配置（若不存在则使用默认值/环境变量）
load_dotenv()


class Config:
    """应用配置项。字段与 .env.example 一一对应，方便对照填写。"""

    # MySQL 连接信息
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "city_price_monitor")

    # Flask session 密钥（生产环境务必替换为随机字符串）
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-secret-key-please-change")

    # 分页大小：物价记录列表每页条数
    RECORD_PAGE_SIZE = 15

    # 预警分层的“关注”阈值占 warning_rate 的比例
    # 偏离度超过 warning_rate 记为“异常”，超过其一半记为“关注”
    WATCH_RATIO = 0.5


def mysql_conn_kwargs(with_db=True):
    """返回 pymysql.connect 的关键字参数，统一 charset 为 utf8mb4。"""
    kwargs = {
        "host": Config.DB_HOST,
        "port": Config.DB_PORT,
        "user": Config.DB_USER,
        "password": Config.DB_PASSWORD,
        "charset": "utf8mb4",
        "autocommit": False,
    }
    if with_db:
        kwargs["database"] = Config.DB_NAME
    return kwargs
