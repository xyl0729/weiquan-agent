# 同轮 regeneration 存储/API 审查

## 实施与验证计划

范围仅限 app/db/session.py、postgres.py、contracts.py，以及两个新增测试文件。本轮不修改 service、pipeline、frontend，不提交/推送/部署，不读取 .env 或凭据。

1. 新增 tests/test_regeneration_postgres.py：同一存储行为矩阵跑 SQLite；配置 TEST_POSTGRES_URL 时使用现有 Alembic + 随机 owner + finally 清理模式跑真实 PostgreSQL。独立 SQLAlchemy 契约测试检查锁、事务、JSONB CAS、usage 与审计原子性。
2. 新增 tests/test_regeneration_security.py：真实注册、邮件验证码、登录 cookie、CSRF、隐私接受、跨 owner 与历史投影；只替换外部邮件/CAPTCHA/模型适配器，不绕过认证依赖。
3. 先证明成本缺失，再以最小存储修复保持现有 usage 合并语义；复跑新增与既有相关测试。
4. 补充结果、服务层观察和未验证外部依赖。当前只检查 TEST_POSTGRES_URL 是否配置，结果为未配置，不输出连接串。

不执行计划模板中的提交步骤（按任务明确禁止）。
