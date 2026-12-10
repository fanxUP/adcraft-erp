# 验收记录

## 已部署版本

- 运行时整改提交 `3ad6bb71d6e862c0ef28807e030a8c232358905b` 和收尾提交 `2105be1fae9ec1eecca9745b86dd02e0a564978e` 已发布到 GitHub `master`。
- 收尾提交的 GitHub Actions `48564168377` 全部通过：后端测试、前端质量检查和基础设施检查。
- 服务器 `192.168.0.102` 已部署收尾提交；服务器 `HEAD` 与 `.deployed-commit` 均为 `2105be1fae9ec1eecca9745b86dd02e0a564978e`。
- 部署后 `adcraft-backend` 和 Nginx 均为 active，API 健康检查显示数据库正常，首页 HTTP 200。
- 两次部署均未执行数据库迁移或生产业务数据写入。

## 本轮补充修复与验证

- 修正历史任务补关联测试夹具：隔离后续订单阶段汇总，并断言汇总仍被调用。
- 增加外协任务同次调价和完工的回归测试，确认有未付余额时仍显示“已完成”而非“已结算”。
- 增加项目成本服务端分页、筛选和双权限回归测试。
- 增加前端回归检查：保留旧订单客户 ID；成本汇总失败时显示“未加载”、不以零计入合计，并保留重试入口。
- `frontend/package-lock.json` 将仅开发依赖中的 `minimatch` 从 `11.0.9` 更新到 `11.0.12`，修复低危告警；没有新增直接依赖。

验证结果：

- 后端：`python3 -m pytest -q`，在 Python 3.13.2、本机数据库测试 URL 全部清空的隔离环境中 **1486 通过、115 跳过**。跳过项需要专用 PostgreSQL 测试库；因此这不是 CI 的完整数据库验证。
- 新增/修正的 4 个后端定向用例：**4 通过**。
- 前端：`npm ci` 后 `npm test`，**45 个测试文件、320 项通过**。
- `npm run lint` 通过。
- `npm run build` 通过，包含 `vue-tsc --noEmit`、Vite 生产构建和首屏包体检查。
- `npm audit --audit-level=low` 与 `npm audit --omit=dev` 均为 **0 项漏洞**。
- `python3 -m compileall -q app tests` 与 `git diff --check` 通过。

## 验证边界

- 本机没有配置专用 PostgreSQL 测试 URL，115 项数据库集成测试在本地未执行；GitHub CI 已使用隔离数据库完成后端测试及空库迁移。
- 未使用生产业务记录进行浏览器写操作回归，没有改动订单或财务数据。
