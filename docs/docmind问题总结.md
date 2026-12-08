# DocMind 问题总结

> 记录开发过程中遇到的问题、根因与解决方案。本篇：Alembic 数据库迁移接入。

## 一、为什么需要 Alembic

### 原来的做法

项目用 `init_db()` 直接建表：

```python
async with engine.begin() as conn:
    await conn.run_sync(Base.metadata.create_all)
```

`create_all` 只做一件事：**表不存在就创建**。它不会检查已有表是否缺少列、列类型是否变了、索引是否该加。

### 暴露出的问题

给 `chat_messages` 加 `attachments` 列时踩到了：

1. **`create_all` 不会给已存在的表补列。** 改了模型，代码跑起来直接报 `column "attachments" does not exist`。
2. **只能手动 `ALTER TABLE` 救急。** 那次是手工连库执行了一条 SQL，一次性脚本用完即删。
3. **新环境无法复现。** 这条 ALTER 不在代码里，新同事拉代码、换台机器、部署到测试环境，都得重新问"当时执行了什么 SQL"。
4. **没有版本概念。** 线上数据库到底处于哪个结构状态，没人说得清，也没法回滚。

### Alembic 解决什么

把「数据库结构变更」变成**代码文件**，像管理代码一样管理它：

- 每次改动生成一个迁移脚本，记录 `upgrade()` 和 `downgrade()`
- 脚本按版本链组织，数据库里用 `alembic_version` 表记录当前处在哪一版
- 只需 `alembic upgrade head` 即可把任意环境拉到最新结构
- 可以 `downgrade` 回滚
- `alembic check` 能只读比对「模型 vs 实际库」，改了模型忘记写迁移会立刻被发现

## 二、接入步骤

所有命令在 `backend/` 目录下执行。

### 1. 安装并生成骨架

```bash
pip install alembic
python -m alembic init alembic
```

生成 `alembic/env.py`、`alembic.ini`、`alembic/script.py.mako`、`alembic/versions/`。

### 2. 改写 `env.py`

默认模板用同步引擎，而本项目只装了 `asyncpg`、没有 psycopg/psycopg2，同步模板跑不起来。改为 async 方案：

```python
async def run_async_migrations():
    connectable = create_async_engine(DATABASE_URL, poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)   # Alembic 上下文是同步的，用它桥接
    await connectable.dispose()
```

同时设置 `target_metadata = Base.metadata`，并从 `.env` 的 `DATABASE_URL` 读取连接串（密码不进版本库）。

### 3. 改写 `alembic.ini`

`sqlalchemy.url` 留空（由 `env.py` 覆盖），并给迁移文件名加时间戳前缀便于排序。

### 4. 连库自检

```bash
python -m alembic current
python -m alembic check
```

`check` 返回 `No new upgrade operations detected.` —— 说明库结构与 `models` 完全一致，基线可以零风险接入。

### 5. 生成基线迁移

**这一步需要特殊处理。** 现库由 `create_all` + 手动 ALTER 建出，直接对它跑 autogenerate 只会得到一个**空迁移**（因为库和模型本来就一致）。空迁移有两个坏处：新环境没法用它在空库建表；将来也无从追溯结构从哪来。

正确做法是让 Alembic 对着**空库**生成「从零建出全部表」的完整脚本：

```sql
CREATE DATABASE docmind_baseline_tmp;
-- 连入临时库
CREATE EXTENSION IF NOT EXISTS vector;
```

```bash
DATABASE_URL="...docmind_baseline_tmp" python -m alembic revision --autogenerate -m "baseline initial schema"
```

得到 `versions/20261208_1627-116f21586167_baseline_initial_schema.py`，覆盖全部 7 张表、7 个索引、`attachments` 列和 `VECTOR(1024)`。

> 环境变量能覆盖 `.env`，是因为 `load_dotenv()` 默认 `override=False`。

### 6. 手工修正 autogenerate 的遗漏

生成脚本缺两处，必须手动补：

```python
import pgvector.sqlalchemy.vector                     # 用到 VECTOR 却没 import，会 NameError

def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")   # 新环境没装扩展就建不出 embedding 列
```

### 7. 实测 + 标记正式库

```bash
# 临时库上真跑一遍，确认能从零建库
DATABASE_URL="...docmind_baseline_tmp" python -m alembic upgrade head
DATABASE_URL="...docmind_baseline_tmp" python -m alembic check

# 正式库只标记版本，不执行任何 DDL
python -m alembic stamp head
```

`stamp` 只往 `alembic_version` 表写一行版本号，不碰表结构和数据。标记后 `alembic current` 显示 `116f21586167 (head)`，`check` 仍报无差异，原有 19 条 `chat_messages` 完好。

### 8. 清理

删除临时库，补 `requirements.txt`（`alembic>=1.13`），更新 `db.py` 中 `init_db()` 的注释。

## 三、踩过的坑

### 1. `alembic.ini` 里不能写中文注释

写中文后所有 alembic 命令直接崩溃：

```
UnicodeDecodeError: 'gbk' codec can't decode byte 0x80 in position 386
```

**根因**：Alembic 用 `encoding="locale"` 读 ini 文件，Windows 上就是 GBK，中文无法解码。
**解决**：ini 文件内注释一律用英文。

### 2. autogenerate 不保证生成的脚本可执行

它只比对结构、吐 SQL，不负责补齐依赖。生成后必须人工 review，尤其是自定义类型（pgvector）和扩展依赖。

### 3. `create_all` 与 Alembic 的关系

`init_db()` 仍然存在并被调用，作为兜底。两者结构已验证一致，但**改了模型必须写迁移**，不能指望 `create_all` 补列。

## 四、日常用法

```bash
python -m alembic revision --autogenerate -m "说明"   # 改完 models 后生成迁移
python -m alembic upgrade head                        # 应用
python -m alembic check                               # 只读，查模型与库有无差异
python -m alembic downgrade -1                        # 回滚一步
python -m alembic current                             # 看当前版本
```

## 五、结果

| 项 | 状态 |
|---|---|
| 基线 revision | `116f21586167` |
| 正式库版本 | `116f21586167 (head)` |
| 结构一致性 | `alembic check` 无差异 |
| 数据 | 19 条 `chat_messages` 完好 |
| 依赖 | `alembic>=1.13` 已写入 requirements.txt |

**待办**：`alembic.ini` 与 `alembic/` 目录尚未纳入版本控制，需提交，否则迁移脚本丢失等于白接入。
