# RC1 远端 CI 安全审计整改记录

日期：2026-12-18。基线候选 `v0.1.0-rc.1`，提交 `aa9807848fad2abf5d652c117743a7e7c9751496`。本记录说明 RC1 首次推送触发的远端 CI 发现、依赖修复和 RC2 本地验证。

## RC1 远端 CI 结果

GitHub Actions 对该提交运行了两次相同 workflow：[run 50261011585](https://github.com/fanxUP/adcraft-erp/actions/runs/50261011585) 和 [run 50261011578](https://github.com/fanxUP/adcraft-erp/actions/runs/50261011578)。两次结果一致：后端测试通过、基础设施配置与部署脚本回归通过；前端契约、类型检查、构建、337 项单测和 lint 通过，依赖审计失败。

`npm audit --audit-level=high` 报告：

- 锁定的 Vite 8.3.5 命中 [GHSA-p4f5-76q4-ffq7](https://github.com/advisories/GHSA-p4f5-76q4-ffq7)，受影响范围为 8.3.0 到 8.3.6，修复版本为 8.3.7。公告说明受影响条件是 Vite 开发服务器被显式暴露到网络；项目本地开发命令使用 `--host 0.0.0.0`，因此升级开发工具版本并让 CI 安全门禁通过。
- 锁定的 semver 7.8.5 命中 [GHSA-rfgr-cjwv-66j6](https://github.com/advisories/GHSA-rfgr-cjwv-66j6)，7.8.6 为修复版本。

## RC2 依赖修复

- `frontend/package.json` 将现有 Vite 范围从 `^8.1.5` 收窄到 `~8.3.7`，明确要求采用已修复的 8.3 维护线。
- `frontend/package-lock.json` 解析到 Vite 8.3.7、Rolldown 1.2.19 和 semver 7.8.6；Rolldown 带来对应的传递/可选平台包锁定更新。没有新增直接依赖声明，也没有修改运行时 `dependencies`。
- 本机默认 npm 镜像未实现 audit endpoint；单次命令指定官方 registry 完成审计和锁文件安装，没有改全局 npm 配置。

## 本地验证

环境：Node.js 24.18.0、npm 11.16.0。

| 检查 | 结果 |
|---|---|
| `npm ci --registry=https://registry.npmjs.org` | 通过；306 个包，0 漏洞 |
| `npm audit --audit-level=high --registry=https://registry.npmjs.org` | 通过；0 漏洞 |
| AI 页面契约检查 | 通过；8 个页面、28 个语义控件、93 个命名路由 |
| `npm run build` | 通过；包含 `vue-tsc --noEmit`、Vite 生产构建和 bundle 大小门禁；首屏 171.44 KiB gzip / 200 KiB |
| `npm test` | 通过；51 个文件、337 项测试 |
| `npm run lint` | 通过 |

RC1 标签保持不变。RC2 使用新的候选标签；其 GitHub Actions 结果需在推送后单独确认。正式数据库、迁移和部署没有执行。
