# 城市民生价格监测与异常预警平台

基于 Python 的民生价格监测与异常预警系统：围绕武汉鸡蛋、蔬菜、肉奶等高频民生商品，
采集四个城区（洪山 / 武昌 / 汉口 / 汉阳）的零售价格记录，基于**基准价偏离度、区域价差与可调阈值**
自动识别价格异常并预警，提供数据看板、组合筛选与数据质量管理。

> 所有业务数据均来自本地 MySQL 与种子数据；系统不调用任何外部接口、行情 API 或 AI 服务，
> 断网环境下关键页面依然可以正常打开（Bootstrap 5 / Chart.js 已本地化）。

![数据看板](docs/screenshots/02-dashboard-desktop.png)

## 技术栈

![Flask](https://img.shields.io/badge/Flask-3.0-2563eb)
![MySQL](https://img.shields.io/badge/MySQL-5.7%2B%20%2F%208.0-0ea5e9)
![Bootstrap](https://img.shields.io/badge/Bootstrap-5.3-7952b3)
![Chart.js](https://img.shields.io/badge/Chart.js-4.4-f59e0b)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab)

- 后端：Flask + pymysql（参数化查询，密码 Werkzeug 哈希存储）
- 数据库：MySQL，全库 utf8mb4，三张表
- 前端：Bootstrap 5 + Chart.js（均已本地化到 `static/vendor/`，不依赖 CDN）
- 模板：Jinja2 统一继承 `templates/base.html`
- 配置：python-dotenv 读取 `.env`

## 30 秒启动

```bash
# 1. 复制配置模板并填写你的 MySQL 账号
cp .env.example .env        # Windows: copy .env.example .env

# 2. 安装依赖（国内可加 -i https://pypi.tuna.tsinghua.edu.cn/simple）
pip install -r requirements.txt

# 3. 一键初始化：建库、建表、演示账号、近 30 天种子数据
python init_db.py

# 4. 启动
python app.py               # 访问 http://127.0.0.1:5000
```

演示账号：

| 账号 | 密码 | 角色 | 权限 |
| --- | --- | --- | --- |
| `user` | `user123` | 普通用户 | 录入价格；只能修改/删除自己的记录 |
| `admin` | `admin123` | 管理员 | 查看全部记录、数据质量检查、维护基准价与阈值 |

## 设计说明

### 数据库设计（三张表）

```
users (1) ───< price_record >─── (1) goods_base
```

| 表 | 说明 | 关键字段 |
| --- | --- | --- |
| `users` | 用户表 | username 唯一、password 哈希、role(user/admin) |
| `goods_base` | 商品基准预警库 | goods_name 唯一、category、unit、normal_price 基准价、warning_rate 预警阈值 |
| `price_record` | 物价记录 | goods_id 外键、price、location(洪山/武昌/汉口/汉阳)、shop_name、record_date、user_id 外键 |

全库 `utf8mb4`；外键约束保证记录不悬空；`record_date` 建索引支撑近 30 天统计。

### 核心预警规则

```
偏离度 = (采集价 - 基准价) / 基准价

偏离度 > warning_rate            → 异常（红色预警，进入预警清单）
偏离度 > warning_rate × 0.5      → 关注（橙色提示）
其余                             → 正常
```

`normal_price` 与 `warning_rate` 均可由管理员在线调整，调整后看板、预警清单、
记录列表的偏离度与风险等级**全部实时变化**（阈值即“权重”，越大越宽松）。

### 辅助分析指标（可解释，不做预测）

- **近 30 天均价**：趋势折线图与商品总览的均价参考
- **环比**：近 7 天均价 vs 前 7 天均价的变化率
- **区域价差**：同一商品四个城区均价的最高-最低区间参考
- **风险分层**：正常 / 关注 / 异常三级，全部来自偏离度与阈值的直接比较

### 种子数据思路（演示数据，非实时行情）

种子数据按“近 30 天”相对当前日期生成（固定随机种子，任何机器结果一致），并设计了明确的故事线：

- **鸡蛋**：近 30 天缓慢上涨（5.6 → 6.5 元/斤），末期洪山区某便民点连续三天 8.2-8.5 元，触发预警（偏离约 37%）
- **大白菜**：整体 1.5-2.0 元/斤，汉口商圈某超市两天 3.05-3.20 元，明显异常（偏离约 78%）
- **五花肉**：整体稳定在 24-25.5 元，个别店铺略高但不触发
- **纯牛奶**：区域差异小，武昌某超市短暂 4.5 元/盒，触发预警（偏离约 41%）
- **区域梯度**：汉口（商圈）> 洪山（高校区）> 武昌 > 汉阳（居民区），体现正常的区域价差

### 权限与统计口径

- 未登录：可浏览首页、看板、记录列表（只读引导）
- 普通用户：新增记录；只能修改/删除**自己**的记录；越权访问统一 403
- 管理员：查看全部记录、删除脏数据、维护基准价与阈值、数据质量检查（未来日期 / 空关键字段 / 极端价格 / 疑似重复）
- 统计口径统一为**近 30 天**（`record_date >= CURDATE() - 30`），看板指标实时查询计算，不写死

## 使用说明

1. **管理员登录** `admin/admin123` → 数据看板可见异常预警清单与风险总览 →「数据质量」页查看基准价维护与质量检查。
2. **普通用户登录** `user/user123` →「录入价格」提交一条鸡蛋 8.8 元/斤 → 自动计算偏离度并标红。
3. **组合筛选**：物价记录页按商品 + 区域 + 时间段筛选，统计条实时显示筛选口径（条数 / 均价 / 异常数）。
4. **管理员调参**：数据质量页把鸡蛋基准价 6.20 改为 6.60 → 看板偏离度与风险等级立即变化。

## 推荐演示顺序

```
管理员登录 → 看预警清单与数据质量 → 普通用户录一条鸡蛋异常高价 → 自动标红
→ 看板刷新出现 → 用户修改/删除该记录 → 管理员调整基准价 → 异常数量与偏离度实时变化
```

## 页面截图（均为系统真实页面）

| 文件 | 内容 |
| --- | --- |
| `docs/screenshots/01-index-desktop.png` | 首页：一句话定位、3 个核心指标卡、最近异常预警 |
| `docs/screenshots/02-dashboard-desktop.png` | 数据看板：趋势折线、品类均价柱状图、风险总览、预警清单 |
| `docs/screenshots/03-dashboard-filtered.png` | 看板按商品筛选后的趋势图 |
| `docs/screenshots/04-records-desktop.png` | 物价记录列表与组合筛选 |
| `docs/screenshots/05-records-filtered.png` | 商品 + 区域组合筛选结果与统计口径 |
| `docs/screenshots/06-login.png` / `07-add-form-validation.png` | 登录页 / 新增表单字段级校验 |
| `docs/screenshots/08-record-added-warning.png` | 新增异常高价后列表自动标红 |
| `docs/screenshots/10-403.png` | 普通用户访问管理页被拦截 |
| `docs/screenshots/11-quality-admin.png` | 数据质量：概览、基准价维护、脏数据检查 |
| `docs/screenshots/12-dashboard-after-adjust.png` | 管理员调整基准价后看板实时变化 |
| `docs/screenshots/13~16-*.png` | 移动端导航 / 看板 / 记录 / 录入 |

## 常见问题排查

| 现象 | 排查 |
| --- | --- |
| `Can't connect to MySQL server` | MySQL 未启动；`.env` 的 DB_HOST/DB_PORT 错误；端口被占用 |
| `Access denied for user` | `.env` 的 DB_USER/DB_PASSWORD 错误；账号无 CREATE/INSERT 权限 |
| 中文乱码 | 确认数据库为 utf8mb4（init_db.py 已默认处理）；终端编码设为 UTF-8 |
| 端口 5000 被占用 | 修改 `app.py` 末尾 `port=5000` 或关闭占用进程 |
| 依赖安装失败 | 升级 pip；Windows 如遇编译错误请使用 Python 3.10-3.12 官方安装包 |
| 重置演示数据 | `python init_db.py --reset`（删除重建整个数据库） |

## 项目结构

```
city-price-monitor/
├── app.py                  # Flask 主应用（路由、权限、预警规则、统计查询）
├── config.py               # 环境变量配置（python-dotenv）
├── db.py                   # pymysql 连接工厂（utf8mb4 / DictCursor）
├── init_db.py              # 一键初始化：建库建表、演示账号、种子数据
├── requirements.txt
├── .env.example            # 配置模板（真实 .env 不入库）
├── static/
│   ├── css/style.css       # 全站视觉（民生蓝 + 浅橙，红色仅用于预警）
│   ├── js/main.js          # 删除确认、提示消失、Chart.js 渲染
│   └── vendor/             # 本地化 bootstrap.min.css / bootstrap.bundle.min.js / chart.umd.min.js
├── templates/              # Jinja2 模板，全部继承 base.html
└── docs/screenshots/       # 真实页面截图
```

## License

MIT（见 [LICENSE](LICENSE)）。项目为 Python 结课作品，数据均为演示种子数据，不构成任何价格指导。
