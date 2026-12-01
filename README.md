# 应急救灾协同台

指挥部、救援队和物资中心协同管理灾害事件、调度救援队伍、调配应急物资、跟踪人员搜救并记录灾后损失与恢复进展。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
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
| 灾害事件 | `disaster_event` | 灾害 | 灾害名称、灾害类型、发生地点 |
| 队伍调度 | `team_deploy` | 调度单 | 队伍名称、出动人数、装备清单 |
| 物资调配 | `material_alloc` | 调配单 | 物资名称、调配数量、来源站点 |
| 搜救跟踪 | `search_rescue` | 搜救记录 | 搜救区域、搜救对象、搜救状态 |
| 物资储备 | `supply_station` | 储备站 | 站点名称、站点位置、物资品类 |
| 医疗救治 | `first_aid` | 救治记录 | 伤者姓名、伤情类别、救治措施 |
| 通信保障 | `comm_tower` | 通信站 | 站点位置、覆盖范围、设备类型 |
| 灾民安置 | `affiliate` | 安置记录 | 安置点名称、容纳人数、已安置人数 |
| 损失评估 | `damage` | 损失单 | 评估区域、评估对象、损失类型 |
| 恢复重建 | `restore` | 重建方案 | 方案编号、重建区域、重建内容 |
| 志愿者调配 | `volunteer` | 志愿者 | 姓名、特长、调配岗位 |
| 预警发布 | `warning` | 预警 | 预警编号、预警类型、发布范围 |
| 区域巡逻 | `patrol` | 巡逻记录 | 巡逻区域、巡逻人员、巡逻时间 |
| 社会捐赠 | `donation` | 捐赠记录 | 捐赠方、捐赠内容、评估价值 |
| 避难场所 | `shelter` | 场所 | 场所名称、场所类型、容纳人数 |
| 交通调度 | `transport` | 交通单 | 车辆编号、车辆类型、出发地点 |
| 善后工作 | `aftermath` | 善后记录 | 涉及家庭、善后事项、处理进展 |
| 演练管理 | `training` | 演练记录 | 演练主题、参演单位、演练日期 |
| 技术支撑 | `tech_support` | 支撑记录 | 技术类型、支撑事项、投入设备 |
| 对外联络 | `liaison` | 联络记录 | 联络对象、联络事项、联络方式 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载业务逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 路段整组复查与通行核查联

区域巡逻的巡逻记录可以带 `路段`、`所属线路`、`现场结果` 等字段，按路段整组复查；
复查办结后由区域巡逻签发通行核查联，交通调度凭本车路线对应的核查联发车。

### 复查批次

| 接口 | 说明 |
| --- | --- |
| `GET /api/patrol/segments` | 列出带路段信息的巡逻记录，供多选 |
| `POST /api/patrol/batches` | 打开一组路段的复查批次；同一组路段重复调用返回原批次 |
| `POST /api/patrol/batches/{batch_no}/confirm` | 批量确认复查结果，全部路段有结果后办结 |
| `POST /api/patrol/segments/{patrol_id}/review` | 逐条跟进某一路段：通行 / 整改 |
| `GET /api/patrol/clearances` | 查询通行核查联（原件与车辆联、状态、领取车辆） |

`POST /api/patrol/batches/{id}/actions` 也可以走通用动作接口：
`发起路段复查`、`批量确认复查`、`补登现场结果`。补登现场结果时会按现场描述
（如“塌方/阻断”判为整改，“清除/修复”判为通行）推进这一组检查。

### 规则

- 批次与核查联保存在进程内存（`app/services/patrol_clearance.py`），与示例数据同生命周期。
- 同一组路段再次打开（回包中断后重试、重新进入列表）复用原批次，不生成第二组。
- 每条路段一条原件核查联；重复确认不重签，已随车发出的原件沿用。
- 路段复查不通过时作废该路段尚未使用的核查联与车辆联，已随车发出的保留发车事实。
- 交通调度 `确认发车` 按 `通行路线`（缺省时用 `需求路段`）逐段核验：
  任一路段未获通行资格即整车不放行，状态保持待确认；通过时消耗本车对应的核查联。
- `GET /api/transport/{id}/preflight` 只核验不发车，不产生车辆联。

### 示例数据

`patrol` 5/6 为北环甲段、乙段；`transport` 5 为只走甲段的运补车，6 为经过甲乙两段的绕河车。
