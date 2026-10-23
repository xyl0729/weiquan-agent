# v2 本地运行与构建

更新：2026-10-07。最终测试证据见 [验收记录](v2-acceptance-2026-10-07.md)。只想看页面请优先用 [固定fake的本地演示](v2-local-demo.md)，避免意外读取真实模型配置。

## 构建

在frontend目录执行：

    npm ci
    node --test --test-concurrency=1 tests/*.test.mjs
    npm run typecheck
    npm run build

不再把构建产物覆盖app/web；旧版源码保留用于回退和原契约回归。

## 同源运行

下面的入口会读取实际环境配置，可能连接真实模型/数据库；确认配置和成本后才运行。仓库根目录：

    .venv\Scripts\python.exe -m uvicorn app.vue_main:app --host 127.0.0.1 --port 8000

访问http://127.0.0.1:8000/。Vue入口必须有frontend/dist/index.html，否则明确失败并提示构建，不悄悄退回旧页。

旧版入口app.main:app保留；新容器入口已指定app.vue_main:app。构建时Node阶段npm ci按lockfile安装，产物复制到app/web-v2，Python进程只提供同源静态资源。未执行容器构建或部署，需后续验证。

设计稿显式参数?preview=1&screen=home（由真实UI集成任务接线）；默认页不得出现设计稿假数据。生产账号模式与本地模式由/api/runtime-config决定，网络错误不能授权为local。

## 测试环境限制

Postgres集成需要TEST_POSTGRES_URL。真实DeepSeek冒烟用单独临时数据与合成案情，不能写入用户数据库。不要输出.env或密钥。
