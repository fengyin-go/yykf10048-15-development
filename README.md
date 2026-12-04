# 租约调度网关

接收执行请求，按任务类型分配带过期时间的租约并核对抗体回执与超时回收。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              21个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/receipt.py   逐项签收单批次/恢复/凭据专用接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 接收端点 | `endpoint` | 接收端点 | 端点地址、协议类型、认证方式 |
| 租约分配 | `lease` | 租约 | 租约编号、任务类型、分配时间 |
| 回执核验 | `callback` | 回执 | 回执编号、关联租约、轮次、回执状态、可退回 |
| 逐项签收单 | `receipt` | 签收单 | 签收单编号、批次编号、回执编号、签收结果、结案编号 |
| 超时回收 | `timeout` | 超时回收 | 租约编号、超时时长、回收时间 |
| 队列管理 | `queue` | 队列 | 队列名称、最大长度、当前积压 |
| 重试策略 | `retry` | 重试策略 | 策略名称、最大次数、退避间隔 |
| 流量控制 | `throttle` | 流量控制 | 控制名称、窗口时长、请求上限 |
| 执行器状态 | `worker` | 执行器 | 执行器编号、运行状态、当前任务 |
| 路由规则 | `routing` | 路由规则 | 规则名称、匹配条件、目标队列 |
| 审计日志 | `audit` | 审计日志 | 事件时间、事件类型、租约编号 |
| 黑名单 | `blacklist` | 黑名单 | 来源标识、封禁原因、封禁时间 |
| 配额配置 | `quota` | 配额 | 配额名称、周期类型、最大调用 |
| 定时任务 | `schedule` | 定时任务 | 任务名称、cron表达式、上次执行 |
| 依赖检查 | `dependency` | 依赖检查 | 检查名称、前置任务、超时阈值 |
| 优雅停服 | `drain` | 优雅停服 | 停服时间、排空窗口、未完成任务 |
| 告警规则 | `alert` | 告警规则 | 规则名称、监控指标、告警阈值 |
| 检查点 | `checkpoint` | 检查点 | 检查点名称、快照时间、恢复位置 |
| 死信队列 | `deadletter` | 死信 | 死信编号、原始队列、失败原因 |
| 命名空间 | `namespace` | 命名空间 | 空间名称、隔离级别、资源限制 |
| 熔断规则 | `circuit` | 熔断规则 | 规则名称、失败阈值、半开探测 |

## 逐项签收单（receipt）

执行器按批次提交回执（如 C1/C2/C3），签收单把整批拆成逐项结果，替代过去只能逐条
确认的回执核验：

- 批次内逐项独立核验，单项错误不影响其他独立租约的签收与结案。
- 旧轮回执（如迟到的 C2）判「旧轮回执」拒收，只能用新轮真实结果补办。
- 同一回执重复提交只生效一次租约结案，结案编号沿用原号；每次提交的原始结果都按
  批次保留在签收单里。
- 租约分配在同一事务内按同批核验结果各自结案，办理结果回写回执核验清单
  （含「可退回」「结案编号」），已签收并清理原结果的回执不再判成可退回补报。
- 执行器补交清理凭据时在原签收关联上继续核验，不新建关联、不改结案编号，值班员可
  按租约对照历史批次的每项结果。

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/api/receipt/batches` | POST | 提交一个批次，逐项返回签收结果与结案编号 |
| `/api/receipt/batches/{批次编号}/recover` | POST | 重连恢复：就地办结批次内残留草稿项 |
| `/api/receipt/evidence` | POST | 在原关联上补录实际清理凭据 |
| `/api/receipt/receipts/{回执编号}/returnable` | GET | 查询回执是否还可退回补报 |
| `/api/receipt/leases/{租约编号}/history` | GET | 值班员按租约对照每项历史签收结果 |

签收单同时注册为普通业务模块，支持工作台列表、登记、导出与「逐项签收/拒收登记/
凭据补录」动作；批次与凭据的联动逻辑只在 `app/services/receipt.py` 内实现。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
