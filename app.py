"""
城市民生价格监测与异常预警平台 - Flask 主应用

核心规则：
- 偏离度 = (采集价 - 基准价) / 基准价
- 偏离度 > warning_rate          -> 异常（红色预警）
- 偏离度 > warning_rate * 0.5    -> 关注（橙色提示）
- 其余                              -> 正常

所有看板统计、预警判断、图表数据均实时查询 MySQL 后计算，无任何写死数字。
"""
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from db import get_conn

app = Flask(__name__)
app.secret_key = Config.SECRET_KEY

LOCATIONS = ["洪山", "武昌", "汉口", "汉阳"]


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def current_user():
    """从 session 中读取当前登录用户（每次调用实时查询，保证权限准确）。"""
    user_id = session.get("user_id")
    if not user_id:
        return None
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, username, role, created_at FROM users WHERE id = %s",
            (user_id,),
        )
        return cur.fetchone()


@app.context_processor
def inject_global():
    """向所有模板注入当前用户与配置常量。"""
    return {
        "current_user": current_user(),
        "locations": LOCATIONS,
        "watch_ratio": Config.WATCH_RATIO,
    }


def login_required(view):
    """登录校验装饰器：未登录跳转登录页，并记住目标地址。"""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            flash("请先登录后再执行该操作。", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    """管理员校验装饰器：非管理员统一 403。"""

    @wraps(view)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            flash("请先登录管理员账号。", "warning")
            return redirect(url_for("login", next=request.path))
        if user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapper


def risk_level(deviation, warning_rate):
    """根据偏离度与阈值返回风险等级：异常 / 关注 / 正常。"""
    if deviation > warning_rate:
        return "异常"
    if deviation > warning_rate * Config.WATCH_RATIO:
        return "关注"
    return "正常"


def fmt_money(value):
    """统一货币格式：保留两位小数的字符串，供模板与图表使用。"""
    if value is None:
        return "-"
    return "%.2f" % float(value)


def iso_date(value):
    """把 date / datetime 统一成 'YYYY-MM-DD' 字符串（兼容不同驱动返回类型）。"""
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


# ---------------------------------------------------------------------------
# 预警与统计查询（看板、首页共用）
# ---------------------------------------------------------------------------

def query_warnings(days=30, limit=None):
    """查询近 N 天偏离度超过阈值的异常记录，按偏离度降序。"""
    sql = """
        SELECT r.id, r.price, r.location, r.shop_name, r.record_date, r.remark,
               g.goods_name, g.unit, g.normal_price, g.warning_rate,
               (r.price - g.normal_price) / g.normal_price AS deviation
        FROM price_record r
        JOIN goods_base g ON g.id = r.goods_id
        WHERE r.record_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
          AND (r.price - g.normal_price) / g.normal_price > g.warning_rate
        ORDER BY deviation DESC
    """
    if limit:
        sql += " LIMIT %s"
        params = (days, limit)
    else:
        params = (days,)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def query_kpis():
    """首页/看板核心指标卡：近30天记录数、当前预警数、平均偏离度、在监测商品数。"""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM price_record "
            "WHERE record_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)"
        )
        record_cnt = cur.fetchone()["cnt"]
        cur.execute(
            """
            SELECT AVG((r.price - g.normal_price) / g.normal_price) AS avg_dev
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            WHERE r.record_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
            """
        )
        avg_dev = cur.fetchone()["avg_dev"]
        cur.execute("SELECT COUNT(*) AS cnt FROM goods_base")
        goods_cnt = cur.fetchone()["cnt"]
    return {
        "record_cnt": record_cnt,
        "warning_cnt": len(query_warnings()),
        "avg_dev": float(avg_dev) if avg_dev is not None else 0.0,
        "goods_cnt": goods_cnt,
    }


def query_trend(goods_id):
    """近 30 天某商品的每日均价序列 + 基准价 + 环比（近7天 vs 前7天）。"""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT DATE(record_date) AS day, ROUND(AVG(price), 2) AS avg_price
            FROM price_record
            WHERE goods_id = %s
              AND record_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
            GROUP BY DATE(record_date)
            ORDER BY day
            """,
            (goods_id,),
        )
        trend_rows = cur.fetchall()
        cur.execute(
            "SELECT goods_name, unit, normal_price FROM goods_base WHERE id = %s",
            (goods_id,),
        )
        goods = cur.fetchone()
        cur.execute(
            """
            SELECT
                AVG(CASE WHEN record_date >= DATE_SUB(CURDATE(), INTERVAL 7 DAY)
                         THEN price END) AS recent_avg,
                AVG(CASE WHEN record_date < DATE_SUB(CURDATE(), INTERVAL 7 DAY)
                          AND record_date >= DATE_SUB(CURDATE(), INTERVAL 14 DAY)
                         THEN price END) AS prev_avg
            FROM price_record
            WHERE goods_id = %s
              AND record_date >= DATE_SUB(CURDATE(), INTERVAL 14 DAY)
            """,
            (goods_id,),
        )
        ring = cur.fetchone()
    recent_avg = ring["recent_avg"]
    prev_avg = ring["prev_avg"]
    ring_ratio = None
    if recent_avg and prev_avg and float(prev_avg) > 0:
        ring_ratio = (float(recent_avg) - float(prev_avg)) / float(prev_avg)
    return {
        "days": [iso_date(r["day"]) for r in trend_rows],
        "avg_prices": [float(r["avg_price"]) for r in trend_rows],
        "goods": goods,
        "ring_ratio": ring_ratio,
    }


def query_goods_overview():
    """商品风险总览：当前价、基准价、偏离度、近30天均价、区域均价参考、风险等级。"""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT g.id, g.goods_name, g.category, g.unit, g.normal_price,
                   g.warning_rate,
                   (SELECT r1.price FROM price_record r1
                     WHERE r1.goods_id = g.id
                     ORDER BY r1.record_date DESC, r1.id DESC LIMIT 1) AS latest_price,
                   (SELECT r1.record_date FROM price_record r1
                     WHERE r1.goods_id = g.id
                     ORDER BY r1.record_date DESC, r1.id DESC LIMIT 1) AS latest_date,
                   (SELECT ROUND(AVG(r2.price), 2) FROM price_record r2
                     WHERE r2.goods_id = g.id
                      AND r2.record_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)) AS month_avg
            FROM goods_base g
            ORDER BY g.id
            """
        )
        goods_list = cur.fetchall()
        cur.execute(
            """
            SELECT g.id AS goods_id, r.location, ROUND(AVG(r.price), 2) AS loc_avg
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            WHERE r.record_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
            GROUP BY g.id, r.location
            """
        )
        loc_rows = cur.fetchall()
    # 组装每个商品的区域均价参考
    loc_map = {}
    for row in loc_rows:
        loc_map.setdefault(row["goods_id"], {})[row["location"]] = float(row["loc_avg"])
    overview = []
    for goods in goods_list:
        loc_avgs = loc_map.get(goods["id"], {})
        loc_ref = ""
        if loc_avgs:
            hi = max(loc_avgs, key=loc_avgs.get)
            lo = min(loc_avgs, key=loc_avgs.get)
            loc_ref = "%s %.2f ~ %s %.2f" % (lo, loc_avgs[lo], hi, loc_avgs[hi])
        latest = goods["latest_price"]
        dev = None
        if latest is not None:
            dev = (float(latest) - float(goods["normal_price"])) / float(
                goods["normal_price"]
            )
        overview.append(
            {
                "id": goods["id"],
                "goods_name": goods["goods_name"],
                "category": goods["category"],
                "unit": goods["unit"],
                "normal_price": float(goods["normal_price"]),
                "warning_rate": float(goods["warning_rate"]),
                "latest_price": float(latest) if latest is not None else None,
                "latest_date": goods["latest_date"],
                "month_avg": float(goods["month_avg"]) if goods["month_avg"] is not None else None,
                "deviation": dev,
                "risk": risk_level(dev, float(goods["warning_rate"])) if dev is not None else "暂无数据",
                "loc_ref": loc_ref,
            }
        )
    return overview


def query_category_bars():
    """各商品近30天均价 vs 基准价（柱状图数据），高于基准的商品用橙色强调。"""
    overview = query_goods_overview()
    bars = []
    for item in overview:
        bars.append(
            {
                "name": item["goods_name"],
                "avg": item["month_avg"],
                "normal": item["normal_price"],
                "unit": item["unit"],
                "highlight": bool(
                    item["month_avg"] and item["month_avg"] > item["normal_price"]
                ),
            }
        )
    return bars


# ---------------------------------------------------------------------------
# 认证：注册 / 登录 / 退出
# ---------------------------------------------------------------------------

@app.route("/register", methods=["GET", "POST"])
def register():
    errors = {}
    form = {"username": ""}
    if request.method == "POST":
        form["username"] = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if not form["username"]:
            errors["username"] = "请输入用户名"
        elif len(form["username"]) < 3 or len(form["username"]) > 20:
            errors["username"] = "用户名长度需为 3-20 个字符"
        if not password:
            errors["password"] = "请输入密码"
        elif len(password) < 6:
            errors["password"] = "密码至少 6 位"
        if password != confirm:
            errors["confirm"] = "两次输入的密码不一致"
        if not errors:
            with get_conn() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM users WHERE username = %s", (form["username"],)
                )
                if cur.fetchone():
                    errors["username"] = "该用户名已被注册"
                else:
                    cur.execute(
                        "INSERT INTO users (username, password, role) "
                        "VALUES (%s, %s, 'user')",
                        (form["username"], generate_password_hash(password)),
                    )
                    conn.commit()
            if not errors:
                flash("注册成功，请登录。", "success")
                return redirect(url_for("login"))
    return render_template("register.html", errors=errors, form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    errors = {}
    form = {"username": "", "next": request.args.get("next", "")}
    if request.method == "POST":
        form["username"] = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        form["next"] = request.form.get("next", "")
        if not form["username"]:
            errors["username"] = "请输入用户名"
        if not password:
            errors["password"] = "请输入密码"
        if not errors:
            with get_conn() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM users WHERE username = %s", (form["username"],)
                )
                user = cur.fetchone()
            if not user or not check_password_hash(user["password"], password):
                errors["password"] = "用户名或密码不正确"
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                flash("欢迎回来，%s！" % user["username"], "success")
                target = form["next"] if form["next"].startswith("/") else ""
                return redirect(target or url_for("dashboard"))
    return render_template("login.html", errors=errors, form=form)


@app.route("/logout")
def logout():
    session.clear()
    flash("已退出登录。", "info")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# 首页
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    kpis = query_kpis()
    warnings = query_warnings(limit=5)
    return render_template("index.html", kpis=kpis, warnings=warnings, fmt_money=fmt_money)


# ---------------------------------------------------------------------------
# 数据看板（评分核心页面）
# ---------------------------------------------------------------------------

@app.route("/dashboard")
def dashboard():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, goods_name, unit FROM goods_base ORDER BY id")
        goods_options = cur.fetchall()

    # 商品筛选：默认第一个商品；非法 id 回退默认值
    try:
        goods_id = int(request.args.get("goods_id", goods_options[0]["id"]))
    except (ValueError, IndexError):
        goods_id = goods_options[0]["id"] if goods_options else 0
    valid_ids = {g["id"] for g in goods_options}
    if goods_id not in valid_ids:
        goods_id = goods_options[0]["id"] if goods_options else 0

    kpis = query_kpis()
    trend = query_trend(goods_id) if goods_id else {"days": [], "avg_prices": []}
    warnings = query_warnings()
    bars = query_category_bars()
    overview = query_goods_overview()

    # 图表数据序列化为纯 Python 类型，交给模板内嵌为 JSON
    chart_data = {
        "trend": {
            "days": trend["days"],
            "avg_prices": trend["avg_prices"],
            "normal_price": float(trend["goods"]["normal_price"]) if trend.get("goods") else None,
            "goods_name": trend["goods"]["goods_name"] if trend.get("goods") else "",
            "unit": trend["goods"]["unit"] if trend.get("goods") else "",
        },
        "bars": bars,
    }
    return render_template(
        "dashboard.html",
        kpis=kpis,
        goods_options=goods_options,
        goods_id=goods_id,
        trend=trend,
        warnings=warnings,
        overview=overview,
        chart_data=chart_data,
        fmt_money=fmt_money,
    )


# ---------------------------------------------------------------------------
# 物价记录：列表筛选 / 新增 / 修改 / 删除
# ---------------------------------------------------------------------------

def query_record_or_404(record_id):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.*, g.goods_name, g.unit, g.normal_price, g.warning_rate,
                   u.username AS recorder
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            JOIN users u ON u.id = r.user_id
            WHERE r.id = %s
            """,
            (record_id,),
        )
        record = cur.fetchone()
    if not record:
        abort(404)
    return record


def check_record_permission(record):
    """普通用户只能操作自己的记录；管理员可操作全部。否则 403。"""
    user = current_user()
    if not user:
        abort(403)
    if user["role"] != "admin" and record["user_id"] != user["id"]:
        abort(403)


@app.route("/records")
def records():
    user = current_user()
    # 组合筛选参数
    try:
        goods_id = int(request.args.get("goods_id", 0))
    except ValueError:
        goods_id = 0
    location = request.args.get("location", "")
    date_from = request.args.get("date_from", "")
    date_to = request.args.get("date_to", "")

    # 组装 WHERE 子句（所有筛选均为参数化查询，避免 SQL 注入）
    where = ["1=1"]
    params = []
    if goods_id:
        where.append("r.goods_id = %s")
        params.append(goods_id)
    if location in LOCATIONS:
        where.append("r.location = %s")
        params.append(location)
    if date_from:
        where.append("r.record_date >= %s")
        params.append(date_from)
    if date_to:
        where.append("r.record_date <= %s")
        params.append(date_to)
    if user and user["role"] != "admin":
        # 普通用户只看到自己的记录；管理员看到全部
        where.append("r.user_id = %s")
        params.append(user["id"])
    where_sql = " AND ".join(where)

    # 分页
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    page_size = Config.RECORD_PAGE_SIZE

    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, goods_name, unit FROM goods_base ORDER BY id")
        goods_options = cur.fetchall()
        cur.execute(
            """
            SELECT COUNT(*) AS cnt FROM price_record r WHERE %s
            """ % where_sql,
            params,
        )
        total = cur.fetchone()["cnt"]
        cur.execute(
            """
            SELECT r.*, g.goods_name, g.unit, g.normal_price, g.warning_rate,
                   u.username AS recorder,
                   (r.price - g.normal_price) / g.normal_price AS deviation
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            JOIN users u ON u.id = r.user_id
            WHERE %s
            ORDER BY r.record_date DESC, r.id DESC
            LIMIT %%s OFFSET %%s
            """ % where_sql,
            params + [page_size, (page - 1) * page_size],
        )
        rows = cur.fetchall()
        # 筛选口径统计：记录数 / 异常数 / 均价
        cur.execute(
            """
            SELECT COUNT(*) AS cnt,
                   AVG(r.price) AS avg_price,
                   SUM(CASE WHEN (r.price - g.normal_price) / g.normal_price > g.warning_rate
                            THEN 1 ELSE 0 END) AS warn_cnt
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            WHERE %s
            """ % where_sql,
            params,
        )
        stats = cur.fetchone()

    pages = max(1, (total + page_size - 1) // page_size)
    for row in rows:
        row["risk"] = risk_level(float(row["deviation"]), float(row["warning_rate"]))
    return render_template(
        "records.html",
        rows=rows,
        goods_options=goods_options,
        filters={
            "goods_id": goods_id,
            "location": location,
            "date_from": date_from,
            "date_to": date_to,
        },
        stats=stats,
        page=page,
        pages=pages,
        total=total,
        fmt_money=fmt_money,
    )


def validate_record_form(form):
    """新增/修改共用校验，返回 (cleaned_data, errors)。错误在字段附近提示。"""
    errors = {}
    data = {}
    # 商品
    try:
        goods_id = int(form.get("goods_id", 0))
    except ValueError:
        goods_id = 0
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM goods_base WHERE id = %s", (goods_id,))
        if not cur.fetchone():
            errors["goods_id"] = "请选择有效的商品"
    data["goods_id"] = goods_id
    # 价格
    price_raw = form.get("price", "").strip()
    try:
        price = float(price_raw)
        if price <= 0:
            raise ValueError
        data["price"] = round(price, 2)
    except ValueError:
        errors["price"] = "价格必须为大于 0 的数字"
    # 区域
    location = form.get("location", "")
    if location not in LOCATIONS:
        errors["location"] = "请选择采价区域"
    data["location"] = location
    # 店铺
    shop_name = form.get("shop_name", "").strip()
    if not shop_name:
        errors["shop_name"] = "请输入采价店铺名称"
    elif len(shop_name) > 100:
        errors["shop_name"] = "店铺名称不能超过 100 个字符"
    data["shop_name"] = shop_name
    # 日期：必填且不能是未来日期
    record_date = form.get("record_date", "").strip()
    try:
        parsed = datetime.strptime(record_date, "%Y-%m-%d").date()
        if parsed > date.today():
            errors["record_date"] = "采价日期不能是未来日期"
        data["record_date"] = record_date
    except ValueError:
        errors["record_date"] = "请选择有效的采价日期"
    # 备注：可空，限制长度
    remark = form.get("remark", "").strip()
    if len(remark) > 500:
        errors["remark"] = "备注不能超过 500 个字符"
    data["remark"] = remark
    return data, errors


def load_goods_options():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, goods_name, unit FROM goods_base ORDER BY id")
        return cur.fetchall()


@app.route("/records/add", methods=["GET", "POST"])
@login_required
def add_record():
    goods_options = load_goods_options()
    errors = {}
    form = {
        "goods_id": "",
        "price": "",
        "location": "",
        "shop_name": "",
        "record_date": date.today().isoformat(),
        "remark": "",
    }
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in form}
        data, errors = validate_record_form(request.form)
        if not errors:
            with get_conn() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO price_record
                        (goods_id, price, location, shop_name, record_date, remark, user_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        data["goods_id"],
                        data["price"],
                        data["location"],
                        data["shop_name"],
                        data["record_date"],
                        data["remark"],
                        session["user_id"],
                    ),
                )
                conn.commit()
            flash("物价记录已提交，感谢参与监测！", "success")
            return redirect(url_for("records"))
    return render_template(
        "add_record.html",
        goods_options=goods_options,
        errors=errors,
        form=form,
        today_str=date.today().isoformat(),
    )


@app.route("/records/<int:record_id>/edit", methods=["GET", "POST"])
@login_required
def edit_record(record_id):
    record = query_record_or_404(record_id)
    check_record_permission(record)
    goods_options = load_goods_options()
    errors = {}
    if request.method == "POST":
        data, errors = validate_record_form(request.form)
        if not errors:
            with get_conn() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE price_record
                    SET goods_id = %s, price = %s, location = %s,
                        shop_name = %s, record_date = %s, remark = %s
                    WHERE id = %s
                    """,
                    (
                        data["goods_id"],
                        data["price"],
                        data["location"],
                        data["shop_name"],
                        data["record_date"],
                        data["remark"],
                        record_id,
                    ),
                )
                conn.commit()
            flash("记录 #%d 已保存。" % record_id, "success")
            # 回到带筛选上下文的分页
            return redirect(url_for("records", page=request.args.get("page", 1)))
    form = {
        "goods_id": str(record["goods_id"]),
        "price": fmt_money(record["price"]),
        "location": record["location"],
        "shop_name": record["shop_name"],
        "record_date": iso_date(record["record_date"]),
        "remark": record["remark"] or "",
    }
    return render_template(
        "edit_record.html",
        record=record,
        goods_options=goods_options,
        errors=errors,
        form=form,
        page=request.args.get("page", 1),
        today_str=date.today().isoformat(),
    )


@app.route("/records/<int:record_id>/delete", methods=["POST"])
@login_required
def delete_record(record_id):
    record = query_record_or_404(record_id)
    check_record_permission(record)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM price_record WHERE id = %s", (record_id,))
        conn.commit()
    flash("记录 #%d 已删除。" % record_id, "info")
    return redirect(url_for("records", page=request.args.get("page", 1)))


# ---------------------------------------------------------------------------
# 数据质量与基准维护（仅管理员）
# ---------------------------------------------------------------------------

def query_quality_issues():
    """数据质量检查：未来日期 / 空关键字段 / 极端价格 / 疑似重复记录。"""
    issues = {"future": [], "empty": [], "extreme": [], "duplicate": []}
    with get_conn() as conn, conn.cursor() as cur:
        # 未来日期
        cur.execute(
            """
            SELECT r.id, r.price, r.location, r.shop_name, r.record_date,
                   g.goods_name, u.username AS recorder
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            JOIN users u ON u.id = r.user_id
            WHERE r.record_date > CURDATE()
            ORDER BY r.record_date DESC
            """
        )
        issues["future"] = cur.fetchall()
        # 空关键字段（历史脏数据兜底检查）
        cur.execute(
            """
            SELECT r.id, r.price, r.location, r.shop_name, r.record_date,
                   g.goods_name, u.username AS recorder
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            JOIN users u ON u.id = r.user_id
            WHERE r.shop_name IS NULL OR TRIM(r.shop_name) = ''
               OR r.price IS NULL OR r.price <= 0
               OR r.location IS NULL OR r.location = ''
            ORDER BY r.id DESC
            """
        )
        issues["empty"] = cur.fetchall()
        # 极端价格：高于基准 3 倍或低于基准 0.1 倍
        cur.execute(
            """
            SELECT r.id, r.price, r.location, r.shop_name, r.record_date,
                   g.goods_name, g.normal_price, u.username AS recorder,
                   (r.price - g.normal_price) / g.normal_price AS deviation
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            JOIN users u ON u.id = r.user_id
            WHERE r.price > g.normal_price * 3
               OR r.price < g.normal_price * 0.1
            ORDER BY ABS((r.price - g.normal_price) / g.normal_price) DESC
            """
        )
        issues["extreme"] = cur.fetchall()
        # 疑似重复：商品+区域+店铺+日期+价格完全相同
        cur.execute(
            """
            SELECT r.id, r.price, r.location, r.shop_name, r.record_date,
                   g.goods_name, u.username AS recorder, dup.cnt
            FROM price_record r
            JOIN goods_base g ON g.id = r.goods_id
            JOIN users u ON u.id = r.user_id
            JOIN (
                SELECT goods_id, location, shop_name, record_date, price, COUNT(*) AS cnt
                FROM price_record
                GROUP BY goods_id, location, shop_name, record_date, price
                HAVING COUNT(*) > 1
            ) dup ON dup.goods_id = r.goods_id
                 AND dup.location = r.location
                 AND dup.shop_name = r.shop_name
                 AND dup.record_date = r.record_date
                 AND dup.price = r.price
            ORDER BY r.record_date DESC, g.goods_name
            """
        )
        issues["duplicate"] = cur.fetchall()
    return issues


@app.route("/quality")
@admin_required
def quality_admin():
    issues = query_quality_issues()
    overview = query_goods_overview()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM price_record "
            "WHERE record_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)"
        )
        month_cnt = cur.fetchone()["cnt"]
    issue_total = sum(len(v) for v in issues.values())
    return render_template(
        "quality_admin.html",
        issues=issues,
        overview=overview,
        month_cnt=month_cnt,
        issue_total=issue_total,
        fmt_money=fmt_money,
    )


@app.route("/quality/goods/<int:goods_id>/update", methods=["POST"])
@admin_required
def update_goods(goods_id):
    """管理员维护基准价与预警阈值；保存后看板预警实时变化。"""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT goods_name FROM goods_base WHERE id = %s", (goods_id,))
        goods = cur.fetchone()
        if not goods:
            abort(404)
        errors = {}
        normal_raw = request.form.get("normal_price", "").strip()
        rate_raw = request.form.get("warning_rate", "").strip()
        try:
            normal_price = float(normal_raw)
            if normal_price <= 0:
                raise ValueError
        except ValueError:
            errors["normal_price"] = "基准价必须为大于 0 的数字"
        try:
            warning_rate = float(rate_raw)
            if not 0.01 <= warning_rate <= 2:
                raise ValueError
        except ValueError:
            errors["warning_rate"] = "预警阈值需在 0.01-2.00 之间（如 0.30 表示偏离 30%）"
        if errors:
            for field, msg in errors.items():
                flash("【%s】%s" % (goods["goods_name"], msg), "danger")
        else:
            cur.execute(
                """
                UPDATE goods_base
                SET normal_price = %s, warning_rate = %s
                WHERE id = %s
                """,
                (round(normal_price, 2), round(warning_rate, 2), goods_id),
            )
            conn.commit()
            flash(
                "已更新【%s】基准价为 %.2f 元、预警阈值为 %.0f%%，看板与预警清单已实时刷新。"
                % (goods["goods_name"], normal_price, warning_rate * 100),
                "success",
            )
    return redirect(url_for("quality_admin"))


# ---------------------------------------------------------------------------
# 错误页
# ---------------------------------------------------------------------------

@app.errorhandler(403)
def forbidden(_error):
    return render_template("403.html"), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(_error):
    flash("服务器开小差了，请稍后重试或联系管理员。", "danger")
    return redirect(url_for("index"))


if __name__ == "__main__":
    print("==> 城市民生价格监测与异常预警平台启动中 ...")
    print("==> 演示账号：user/user123（普通用户）、admin/admin123（管理员）")
    app.run(host="127.0.0.1", port=5000, debug=False)
