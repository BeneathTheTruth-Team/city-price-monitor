"""
初始化脚本：一键完成建库、建表、演示账号、种子数据。

用法：
    python init_db.py            # 幂等初始化（可重复执行，不会重复灌入数据）
    python init_db.py --reset    # 重置：删除整个数据库后重新初始化

设计说明：
- 全部使用 utf8mb4，避免中文与 emoji 备注乱码。
- 种子数据按“近 30 天”相对当前日期生成，任何时间初始化都能看到完整的
  趋势折线、环比、异常预警清单，无需手改日期。
- 种子数据是一条有故事线的样本：鸡蛋缓慢上涨并在末期触发预警、汉口白菜
  异常高价、五花肉整体稳定、武昌牛奶短暂偏高、四个区域有轻微价格梯度。
"""
import random
import sys
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from config import Config
from db import get_conn

# ---------------------------------------------------------------------------
# 1. 建库建表
# ---------------------------------------------------------------------------

CREATE_DATABASE_SQL = (
    "CREATE DATABASE IF NOT EXISTS `{}` "
    "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
).format(Config.DB_NAME)

# 三张表的建表语句（IF NOT EXISTS 保证幂等）
TABLE_SQL_LIST = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id INT AUTO_INCREMENT PRIMARY KEY,
        username VARCHAR(50) NOT NULL UNIQUE COMMENT '登录名',
        password VARCHAR(255) NOT NULL COMMENT 'Werkzeug 哈希后的密码',
        role ENUM('user', 'admin') NOT NULL DEFAULT 'user' COMMENT '角色',
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS goods_base (
        id INT AUTO_INCREMENT PRIMARY KEY,
        goods_name VARCHAR(50) NOT NULL UNIQUE COMMENT '商品名称',
        category VARCHAR(30) NOT NULL COMMENT '品类',
        unit VARCHAR(20) NOT NULL COMMENT '计价单位，如 元/斤',
        normal_price DECIMAL(10, 2) NOT NULL COMMENT '基准价',
        warning_rate DECIMAL(5, 2) NOT NULL DEFAULT 0.30 COMMENT '预警阈值(偏离度)',
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS price_record (
        id INT AUTO_INCREMENT PRIMARY KEY,
        goods_id INT NOT NULL COMMENT '关联商品',
        price DECIMAL(10, 2) NOT NULL COMMENT '采集价格',
        location ENUM('洪山', '武昌', '汉口', '汉阳') NOT NULL COMMENT '区域',
        shop_name VARCHAR(100) NOT NULL COMMENT '采价店铺',
        record_date DATE NOT NULL COMMENT '采价日期',
        remark VARCHAR(500) NOT NULL DEFAULT '' COMMENT '备注，可为空',
        user_id INT NOT NULL COMMENT '录入人',
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_record_goods (goods_id),
        INDEX idx_record_date (record_date),
        CONSTRAINT fk_record_goods FOREIGN KEY (goods_id)
            REFERENCES goods_base (id),
        CONSTRAINT fk_record_user FOREIGN KEY (user_id)
            REFERENCES users (id)
    ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]

# ---------------------------------------------------------------------------
# 2. 种子数据内容
# ---------------------------------------------------------------------------

# 商品基准预警库：价格为武汉零售端常见零售价（种子数据，非实时行情）
GOODS_SEED = [
    # (商品名, 品类, 单位, 基准价, 预警阈值)
    ("鸡蛋", "禽蛋", "元/斤", 6.20, 0.30),
    ("大白菜", "蔬菜", "元/斤", 1.80, 0.35),
    ("五花肉", "肉禽", "元/斤", 24.50, 0.30),
    ("纯牛奶", "乳制品", "元/盒", 3.20, 0.30),
    ("西红柿", "蔬菜", "元/斤", 5.20, 0.35),
    ("土豆", "蔬菜", "元/斤", 2.40, 0.30),
    ("上海青", "蔬菜", "元/斤", 4.50, 0.35),
    ("红富士苹果", "水果", "元/斤", 8.80, 0.30),
]

# 四个监测区域及其代表性店铺（区域价格梯度：汉口商圈 > 洪山高校区 > 武昌 > 汉阳）
SHOPS = {
    "洪山": ["广埠屯集贸市场", "街道口生鲜超市", "光谷步行街便民点"],
    "武昌": ["中百仓储(武昌店)", "大成路菜场", "水果湖菜市场"],
    "汉口": ["武商量贩(汉口店)", "江汉路菜场", "常青花园便民市场"],
    "汉阳": ["钟家村菜场", "王家湾生鲜市场", "四新便民菜店"],
}
# 区域价格梯度系数：体现商圈/高校区/居民区的正常价差
LOCATION_FACTOR = {"洪山": 1.03, "武昌": 1.00, "汉口": 1.05, "汉阳": 0.97}

# 每类商品的价格中枢与波动幅度（种子数据的故事线参数）
PRICE_PROFILE = {
    # 商品名: (30 天前中枢价, 每日漂移, 日常波动比例)
    "鸡蛋": (5.60, 0.030, 0.03),        # 缓慢上涨，末期触发预警
    "大白菜": (1.60, 0.004, 0.10),      # 近期整体偏高
    "五花肉": (24.20, 0.005, 0.02),     # 整体稳定
    "纯牛奶": (3.10, 0.000, 0.02),      # 区域差异小，个别店短暂偏高
    "西红柿": (4.80, 0.010, 0.08),
    "土豆": (2.30, 0.002, 0.05),
    "上海青": (4.10, 0.008, 0.08),
    "红富士苹果": (8.40, 0.010, 0.04),
}

# 明确的异常/事件注入：(商品, 区域, 店铺, 几天之前, 价格, 备注)
EVENT_SEED = [
    ("鸡蛋", "洪山", "光谷步行街便民点", 0, 8.50, "临近收摊，摊主称进货价上涨"),
    ("鸡蛋", "洪山", "光谷步行街便民点", 1, 8.40, ""),
    ("鸡蛋", "洪山", "光谷步行街便民点", 2, 8.20, ""),
    ("大白菜", "汉口", "武商量贩(汉口店)", 3, 3.20, "柜组称运输成本上升"),
    ("大白菜", "汉口", "武商量贩(汉口店)", 5, 3.05, ""),
    ("纯牛奶", "武昌", "中百仓储(武昌店)", 5, 4.50, "单盒促销缺货，仅余礼盒装"),
    ("五花肉", "汉阳", "钟家村菜场", 7, 26.80, "周末备货，略有上浮"),
]


def seed_users(cur):
    """创建演示账号（已存在则跳过）。密码哈希存储，禁止明文。"""
    demo_accounts = [
        ("user", "user123", "user"),
        ("admin", "admin123", "admin"),
    ]
    for username, password, role in demo_accounts:
        cur.execute("SELECT id FROM users WHERE username = %s", (username,))
        if not cur.fetchone():
            cur.execute(
                "INSERT INTO users (username, password, role) VALUES (%s, %s, %s)",
                (username, generate_password_hash(password), role),
            )
            print("  已创建演示账号：%s / %s（角色 %s）" % (username, password, role))
        else:
            print("  演示账号 %s 已存在，跳过" % username)


def seed_goods(cur):
    """灌入商品基准预警库。以 goods_name 判重，重复执行不会重复插入。"""
    for name, category, unit, normal_price, warning_rate in GOODS_SEED:
        cur.execute(
            """
            INSERT INTO goods_base (goods_name, category, unit, normal_price, warning_rate)
            VALUES (%s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE goods_name = goods_name
            """,
            (name, category, unit, normal_price, warning_rate),
        )
    print("  商品基准预警库已就绪（%d 个商品）" % len(GOODS_SEED))


def build_seed_records(cur):
    """生成近 30 天物价记录（有故事线的确定性随机样本）。"""
    # 查询商品 id 与录入用户 id
    cur.execute("SELECT id, goods_name FROM goods_base")
    goods_map = {row["goods_name"]: row["id"] for row in cur.fetchall()}
    cur.execute("SELECT id, username FROM users")
    user_map = {row["username"]: row["id"] for row in cur.fetchall()}
    recorder = user_map.get("user") or 1
    manager = user_map.get("admin") or recorder

    random.seed(20261130)  # 固定随机种子，任何机器上生成的样本一致
    today = date.today()
    records = []

    for goods_name, base_id in goods_map.items():
        start_price, drift, noise = PRICE_PROFILE[goods_name]
        for days_ago in range(30, -1, -1):
            record_date = today - timedelta(days=days_ago)
            # 模拟两三天采一次价：按日期与商品错开采样节奏
            if (days_ago + base_id) % 2 != 0:
                continue
            trend_price = start_price + drift * (30 - days_ago)
            for location, shops in SHOPS.items():
                # 每个采样日只覆盖部分区域，避免数据过密且更接近真实采价节奏
                if (days_ago + len(location) + base_id) % 3 == 0:
                    continue
                shop = random.choice(shops)
                jitter = random.uniform(-noise, noise)
                price = round(trend_price * LOCATION_FACTOR[location] * (1 + jitter), 2)
                remark = random.choice(["", "", "", "早市价格", "晚市价格", ""])
                records.append(
                    (base_id, price, location, shop, record_date, remark, recorder)
                )

    # 注入明确的异常/事件记录，保证预警清单一眼可见
    for goods_name, location, shop, days_ago, price, remark in EVENT_SEED:
        record_date = today - timedelta(days=days_ago)
        records.append(
            (goods_map[goods_name], price, location, shop, record_date, remark, manager)
        )

    sql = (
        "INSERT INTO price_record "
        "(goods_id, price, location, shop_name, record_date, remark, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)"
    )
    cur.executemany(sql, records)
    return len(records)


def seed_records(cur):
    """灌入物价记录：仅当表为空时写入，保证幂等。"""
    cur.execute("SELECT COUNT(*) AS cnt FROM price_record")
    count = cur.fetchone()["cnt"]
    if count > 0:
        print("  price_record 已有 %d 条记录，跳过种子数据（可用 --reset 重置）" % count)
        return
    total = build_seed_records(cur)
    print("  已灌入近 30 天样本记录 %d 条（含鸡蛋上涨、汉口白菜异常等故事线）" % total)


# ---------------------------------------------------------------------------
# 3. 初始化流程
# ---------------------------------------------------------------------------

def fail_hint(exc):
    """根据常见异常输出中文排查建议。"""
    msg = str(exc)
    print("\n[初始化失败] %s" % msg)
    if "Can't connect" in msg or "Connection refused" in msg or "Timeout" in msg:
        print("排查建议：")
        print("  1. 确认 MySQL 服务已启动（Windows: net start MySQL；macOS: brew services start mysql；Linux: sudo systemctl start mysql）")
        print("  2. 检查 .env 中 DB_HOST / DB_PORT 是否正确（默认 127.0.0.1:3306）")
        print("  3. 防火墙或安全组是否放行了 MySQL 端口")
    elif "Access denied" in msg:
        print("排查建议：")
        print("  1. 检查 .env 中 DB_USER / DB_PASSWORD 是否正确")
        print("  2. 该账号是否有 CREATE / INSERT 权限（可用 root 账号初始化）")
    elif "Unknown database" in msg:
        print("排查建议：数据库不存在且创建失败，请确认账号具备 CREATE DATABASE 权限。")
    else:
        print("排查建议：检查 MySQL 版本（建议 5.7+ / 8.0）、.env 配置与依赖是否安装完整。")
    sys.exit(1)


def init(reset=False):
    print("==> 正在连接 MySQL %s:%s ..." % (Config.DB_HOST, Config.DB_PORT))
    try:
        # 第一步：不指定数据库连接，确保目标库存在
        with get_conn(with_db=False) as conn, conn.cursor() as cur:
            cur.execute(CREATE_DATABASE_SQL)
        print("==> 数据库 %s 已就绪（utf8mb4）" % Config.DB_NAME)

        # 第二步：连接目标库建表
        with get_conn() as conn, conn.cursor() as cur:
            for sql in TABLE_SQL_LIST:
                cur.execute(sql)
            print("==> 三张表 users / goods_base / price_record 已就绪")

            seed_users(cur)
            seed_goods(cur)
            seed_records(cur)
            conn.commit()

        print("\n初始化完成！启动：python app.py，然后访问 http://127.0.0.1:5000")
        print("演示账号：user/user123（普通用户）、admin/admin123（管理员）")
    except Exception as exc:  # noqa: BLE001 - 统一给出中文排查提示
        fail_hint(exc)


if __name__ == "__main__":
    if "--reset" in sys.argv:
        print("==> 即将删除数据库 %s 并重建（--reset）" % Config.DB_NAME)
        try:
            with get_conn(with_db=False) as conn, conn.cursor() as cur:
                cur.execute("DROP DATABASE IF EXISTS `%s`" % Config.DB_NAME)
                conn.commit()
            print("==> 旧库已删除")
        except Exception as exc:  # noqa: BLE001
            fail_hint(exc)
    init()
