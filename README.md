# 基于 TuGraph 与 GraphRAG 的城市轨道交通智能出行与路径规划系统

本项目使用香港政府资料一线公开的港铁路线、票价和无障碍设施CSV，尝试实现站点查询、路径比较、票价查询和带证据的自然语言问答。数据库固定使用独立图项目 `mtr_transport_homework4`，不操作前三次作业的图。

仓库已有真实 TuGraph 导入、接口调用、模型问答和结果核对记录，详见下文对应文件。这些是已有实验记录，不代表每次修改后都重新验证。默认服务地址为 `http://127.0.0.1:8004/`。本轮完善了前端展示与本文档，按用户要求未启动、编译或运行项目，也未重新调用数据库或模型；新的界面交互效果仍待用户运行验收。截图与演示视频留待后续补录。

本项目面向两类需求：乘客希望比较可解释的路线、查看分支付方式的票价及设施；维护人员需要管理数据变更并追溯来源。业务数据存放在 TuGraph，SQLite 仅存账号、会话和维护审计，不承担交通图检索。

页面提供出行规划、智能问答、票价与无障碍、邻域图谱、账号与连接、知识维护六个入口。路线卡片显示站间数、换乘次数、途经站及线路；票价与设施以表格展示，原始结果保留在可展开的证据区域。页面不把装饰线路图当作实际交通拓扑。

## 1. 数据来源与实际处理结果

数据来自[香港政府资料一线：港铁路线、票价和无障碍设施](https://data.gov.hk/sc-data/dataset/mtr-data-routes-fares-barrier-free-facilities)，提供者为港铁。11份CSV和官方数据字典保存在 `data/raw/` 与 `docs/official_dictionary/`。下载时间、链接、文件长度和SHA-256见 `results/download_manifest.json`；使用数据时应同时遵守[资料一线使用条款](https://data.gov.hk/sc/terms-and-conditions)和提供方适用条款。

原始文件有19,087条CSV数据行，其中铁路站点表末尾存在3条全空记录。不能把原始行数直接等同于有效业务记录数。预处理结果见 `results/data_audit.json`。

|节点类别|本地处理后的数量|
|---|---:|
|Station|168|
|Line|21|
|Fare|13,663|
|FacilityCategory|4|
|Facility|36|
|BusRoute|41|
|BusStop|675|
|BusFare|41|
|合计|14,649|

共输出32,016条关系，包含CONTAINS、NEXT_TO、HAS_FARE、TO_STATION、BELONGS_TO、HAS_FACILITY、SERVES、BUS_NEXT_TO和HAS_BUS_FARE。这些数量已与**TuGraph实际查询结果一致**，导入日志见 `logs/import.json`，最终复核见 `results/final_checks.json`。每一个Fare节点对应一条可关联的原始起终点票价记录，不按乘客类别重复制造节点。

处理过程主要做了以下检查：

- 铁路和轻铁路使用独立编号前缀，依据字典规定的Station ID或Stop ID关联，不根据行号猜测对应关系。
- 巴士路线以REFERENCE_ID关联，ROUTE_ID只能表示路线号码。同一巴士站编号且坐标一致的不同官方名称保留为别名。
- 票价以十进制解析，空值和不可用标记不当作零元；原始支付方式及乘客类别字段分别保留。
- 设施表只有Y表示配置了设施。N记录仍保存在预处理观察表，不导入为“有设施”的关系。
- 191条不能关联端点的票价记录、16条缺少端点的关系及3处相邻重复铁路站点被隔离，详见 `data/processed/quarantine.json`。
- 城际客运文件含历史有效期，保存在历史数据文件中，不用于当前路线或票价答案。

每条节点和关系保留原文件名、从1开始且不含表头的数据记录编号和文件SHA-256。关系按类别、端点及业务属性去重，同时汇总证据。


|官方 CSV|原始数据行（不含表头）|全空行|完全重复行|
|---|---:|---:|---:|
|`airport_express_fares.csv`|14|0|0|
|`barrier_free_facilities.csv`|3,564|0|0|
|`barrier_free_facility_category.csv`|36|0|0|
|`intercity_passenger_services.csv`|44|0|0|
|`light_rail_fares.csv`|4,624|0|0|
|`light_rail_routes_and_stops.csv`|382|0|0|
|`mtr_bus_fares.csv`|41|0|0|
|`mtr_bus_routes.csv`|41|0|0|
|`mtr_bus_stops.csv`|855|0|0|
|`mtr_lines_and_stations.csv`|273|3|2|
|`mtr_lines_fares.csv`|9,216|0|0|

这里采用 `data_audit.json` 的原始行口径；下载清单中的 `records` 排除了全空行，因此两份文件的总数可能相差3行。每字段缺失统计见审计文件中的 `missing_or_unavailable`。缺失、无效关联、去重和节点合并分别统计，不能把删除数量简单相加当作最终节点数。

## 2. 环境与复现

开发环境为Windows、Python 3.10；依赖版本见 `requirements.txt`。以下命令应在本目录运行，不要在Git仓库中保存真实密码或API Key：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
# 在本地编辑.env，填入数据库地址和密码；保持模型调用关闭。
.venv\Scripts\python scripts/download_data.py
.venv\Scripts\python scripts/prepare_data.py
.venv\Scripts\python scripts/import_graph.py --apply
.venv\Scripts\python scripts/create_admin.py
.venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 8004
```

已有云图的使用者应跳过下载、清洗和 `import_graph.py --apply`，直接配置已有连接与账号后启动服务。上面的导入命令仅用于经确认的首次空图构建，不是日常启动步骤。

`download_data.py` 会复用已存在的原始文件，不会强制重新下载；重复执行不能证明获取了最新月度数据。需要更新时，应先保留旧快照，再独立核对新下载文件、哈希及差异，经过维护流程导入。当前脚本不自动解压字典 ZIP，已解压的官方字典随仓库保存在 `docs/official_dictionary/`。

虽然依赖中有 `neo4j` Python 包，它在 `backend/db.py` 中仅作为 Bolt 协议客户端连接 TuGraph；项目不部署或使用 Neo4j 数据库。

`import_graph.py`只允许向专用图执行初次导入，遇到已有标签会停止，不自动清空或覆盖。导入使用TuGraph兼容的自动提交会话和显式批量CREATE，不依赖UNWIND写入行为。导入中断后应先核对实际图状态，不能直接重复执行或删除重建。该流程已实际运行并核对数量；实际标签、属性类型、主键和端点约束保存在 `schema/actual_schema.json`。

打开 `http://127.0.0.1:8004/` 使用页面；接口说明位于 `/docs`。账号存储在被Git忽略的本地SQLite中，密码经过带随机盐的scrypt处理，没有默认管理员密码。本地开发HTTP服务只绑定回环地址；公网部署需另行配置HTTPS、限流与安全Cookie。

### 页面使用顺序

1. 在“账号与连接”注册普通账号并登录；用户名3—40字符，密码12—200字符。管理员由本地 `scripts/create_admin.py` 创建，不提供默认密码。
2. 登录成功后页面加载站点；已有会话刷新页面后可手动点击“加载数据库站点”。同名不同ID在选项中分别保留。
3. 选择起终点并比较路线。两张卡片分别对应最少站间数、最少换乘；方案相同是正常结果。无路可达时不补造连接。
4. 查询起终点完整OD票价，或起点无障碍设施。表格保留官方票价字段，不把未知金额解释为免费。
5. 在智能问答中选择规则模式，或在已确认免费额度时主动选择GraphRAG。示例问题仅填入输入框，点击发送才执行；规则模式不具备完整自然语言路线规划能力，应使用路径页面。
6. 会话编号只支持英文字母、数字、下划线与连字符，长度1—60；更换编号后读取相应历史。接口返回当前用户该会话最近20条记录。
7. 图谱入口读取所选起点的真实一跳有向邻接记录；布局是示意位置，不是地理坐标，也不是全网可视化。
8. 管理员先查看版本审计，再按完整主键、期望版本及来源说明维护知识；普通账号不能提交管理员操作。

### 环境变量与费用边界

|配置|用途与默认策略|
|---|---|
|`TUGRAPH_URI`、`TUGRAPH_USER`、`TUGRAPH_PASSWORD`|现有阿里云 TuGraph Bolt 连接；不得提交真实凭据|
|`TUGRAPH_GRAPH`|固定使用 `mtr_transport_homework4`|
|`MODEL_CALLS_ENABLED`|示例配置为 `false`，不主动开启新模型请求|
|`FREE_QUOTA_ONLY_CONFIRMED`|仅在账户侧免费额度及用完即停已核实后设为 `true`|
|`USER_AUTHORIZED_UNVERIFIED_QUOTA`|历史实验的例外开关；0元预算下应保持 `false`|
|`DASHSCOPE_API_KEY`、`MODEL_NAME`、`MODEL_BASE_URL`|模型提供方连接，仅在用户确认可用免费额度后填写启用|
|`MODEL_BUDGET_CNY`|预算声明；代码不以此变量实现服务端计费拦截|
|`MODEL_MAX_OUTPUT_TOKENS`|限制单次输出长度，不能代替账户侧费用控制|

模型客户端可能读取已有本地缓存；缓存命中不等于新的在线模型调用。前端默认规则模式，页面加载和示例问题按钮均不自动请求模型。仓库不包含私有账号库、真实 `.env` 或模型缓存。

## 3. 图检索与路径规划

### 图谱 Schema

以下属性来自仓库保存的实际 Schema 快照 [`schema/actual_schema.json`](schema/actual_schema.json)。所有节点均使用唯一 `id: STRING` 作为主键，并具有 `active: STRING`、`version: INT64`、`evidence: STRING`。`active` 保存字符串 `true/false`；结构化属性及证据以 JSON 字符串保存，读取时需解析。

|实体|业务属性及 TuGraph 类型（不含上述公共字段）|
|---|---|
|Station|`system: STRING`, `code: STRING`, `name_zh: STRING`, `name_en: STRING`|
|Line|`system: STRING`, `code: STRING`|
|Fare|`currency: STRING`, `amounts: STRING`, `source_table: STRING`|
|FacilityCategory|`name_zh: STRING`, `name_en: STRING`|
|Facility|`name_zh: STRING`, `name_en: STRING`|
|BusRoute|`ROUTE_ID: STRING`, `ROUTE_NAME_CHI: STRING`, `ROUTE_NAME_ENG: STRING`, `IS_CIRCULAR: STRING`, `LINE_UP: STRING`, `LINE_DOWN: STRING`, `REFERENCE_ID: STRING`|
|BusStop|`STATION_NAME_CHI: STRING`, `STATION_NAME_ENG: STRING`, `STATION_LATITUDE: STRING`, `STATION_LONGITUDE: STRING`, `aliases: STRING`|
|BusFare|`ROUTE_ID: STRING`, `FARE_OCTO_ADULT: STRING`, `FARE_OCTO_CHILD: STRING`, `FARE_OCTO_ELDERLY: STRING`, `FARE_OCTO_JOYU: STRING`, `FARE_OCTO_PWD: STRING`, `FARE_OCTO_STUDENT: STRING`, `FARE_SINGLE_ADULT: STRING`, `FARE_SINGLE_CHILD: STRING`, `FARE_SINGLE_ELDERLY: STRING`, `FARE_SINGLE_JOYU: STRING`, `FARE_SINGLE_PWD: STRING`, `FARE_SINGLE_STUDENT: STRING`, `REFERENCE_ID: STRING`|

|关系|起点 → 终点|业务属性（另含 `evidence: STRING`）|
|---|---|---|
|CONTAINS|Line → Station|无额外业务属性|
|NEXT_TO|Station → Station|`line_id: STRING`、`direction: STRING`|
|HAS_FARE|Station → Fare|无额外业务属性|
|TO_STATION|Fare → Station|无额外业务属性|
|BELONGS_TO|Facility → FacilityCategory|无额外业务属性|
|HAS_FACILITY|Station → Facility|`location_zh: STRING`、`location_en: STRING`、`availability: STRING`|
|SERVES|BusRoute → BusStop|`sequence: INT64`、`direction: STRING`|
|BUS_NEXT_TO|BusStop → BusStop|`route_id: STRING`、`direction: STRING`|
|HAS_BUS_FARE|BusRoute → BusFare|无额外业务属性|

设施节点表示设施条目类型，具体车站的配置通过 `HAS_FACILITY` 关系及其位置属性表达；不能把36个设施节点理解为全网仅有36台设备。`NEXT_TO` 是按线路与方向形成的有向边，同一对站点可因线路不同保留不同业务边。当前没有导入缺少来源依据的 `CONNECTS_TO` 步行关系。

```mermaid
flowchart LR
    L[Line] -->|CONTAINS| S[Station]
    S -->|NEXT_TO| T[Station]
    S -->|HAS_FARE| F[Fare]
    F -->|TO_STATION| T
    S -->|HAS_FACILITY| A[Facility]
    A -->|BELONGS_TO| C[FacilityCategory]
    B[BusRoute] -->|SERVES| BS[BusStop]
    BS -->|BUS_NEXT_TO| BT[BusStop]
    B -->|HAS_BUS_FARE| BF[BusFare]
```

### 典型查询与核验

查询模板见 [`queries/retrieval.json`](queries/retrieval.json)，包含拓扑、站点、线路站点、OD票价、设施、巴士站序、度数、换乘站、两跳邻接及线路关联10类查询。以下为复核示例，应在专用图中执行：

```cypher
MATCH (n) RETURN count(n) AS vertices;
MATCH ()-[r]->() RETURN count(r) AS edges;
MATCH (l:Line)-[:CONTAINS]->(s:Station)
RETURN l.id AS line, count(s) AS stations;
MATCH (s:Station)-[:HAS_FACILITY]->(f:Facility)-[:BELONGS_TO]->(c:FacilityCategory)
RETURN s.name_zh AS station, f.name_zh AS facility, c.name_zh AS category LIMIT 20;
```

10类查询放在 `queries/retrieval.json`。自然语言模型只能选目录中的查询及参数，服务端执行固定模板，不能提交任意Cypher、CALL或写操作。Schema感知模块读取TuGraph实际Schema后构造查询计划。

路径接口先从TuGraph读取实际NEXT_TO边，再以“车站、到达线路”为状态搜索。最少站数以站间数优先、换乘次数次优；最少换乘以换乘次数优先、站间数次优。返回有序站点、每段线路、换乘站和所用关系证据。没有运行时间字段，因此不生成行程分钟数。完整OD票价另查，不能通过逐段票价求和代替。

本地真实拓扑的初步检查中，香港站至机场经过3个站间、0次换乘。中环与香港站虽然现实中有关联，但本数据尚未提供可直接使用的站外步行边，因此当前算法不能给出中环至机场的完整路径；不能用常识补造连边来掩盖覆盖缺口。

## 4. GraphRAG实现与费用控制

流程为：读取实际Schema与候选实体 → 选择受控查询 → 执行TuGraph → 汇总数据库行及原文件证据 → 让Qwen仅据证据生成答案 → 检查来源编号。用户历史按账号与会话隔离，仅显式指代词触发站点上下文继承。

`graphrag/model.py`默认不调用模型。默认需要确认免费额度用完即停设置。实验中用户另行明确授权无需等待额度确认、直接调用，因此使用独立的授权配置开启请求，未将服务端免费额度状态伪记为已确认。不自动更换付费模型、地区或重试额度错误。实际计费金额不能从聊天API响应中确定。响应按请求内容缓存，并限制输出Token。免费额度状态未确认时，系统明确返回“仅检索、尚未完成模型生成”，不能宣称已完成GraphRAG实验。

引用编号存在只能证明引用形式有效，不能证明答案每句话都被证据支持，仍需逐题核对。来源中标为用户更新的记录也不能冒充官方事实。

## 5. 账号、维护与版本

普通用户可以查询和保存自己的对话。管理员接口可管理账号状态，对Station、Line、Fare和Facility提交有字段约束的新增、更新或逻辑停用。维护请求记录原属性、说明、操作人及版本，更新采用期望版本匹配，异常状态记录为失败或不确定，不假定数据库操作已回滚。

已实际完成25项节点维护操作与检查，覆盖4类节点的重复主键拒绝、过期版本拒绝、保持原值更新、逻辑停用和恢复，以及负票价拒绝；检查后恢复原业务值和官方证据，版本号继续递增，未添加虚构业务节点。增量关系接口按实际Schema校验端点和字段，已有边拒绝重复，新增关系明确标为用户更新；实际检查覆盖重复关系和错误端点拒绝，尚未用新的真实业务记录验证完整新增生命周期。停用属于可恢复的逻辑删除，不是物理删除；巴士维护、跨进程并发和复杂回滚不在当前验证范围。

## 6. 实际测试结果与分析

|检查范围|实际结果|证据文件|
|---|---|---|
|受控数据库/规则与接口检查|50/50通过|results/integration_details.json|
|节点维护操作及检查|25项通过，业务值已恢复|results/maintenance_checks.json|
|模型首轮自动检查|26/50通过|results/model_details_attempt1.json|
|兼容修正后自动检查|48/50通过|results/model_details.json|
|助理逐题阅读最终答案|44/50符合完整性与证据要求|results/answer_review.json|
|模型两轮上下文、关系约束及保护图数量复核|通过|results/final_checks.json|

模型测试集包含10题站点、10题票价、8题设施、8题路径、4题两跳查询、4题不存在的站点及6题不支持的问题。逐题保存实际Cypher、参数、数据库返回、生成答案、来源和耗时。40题返回生成答案，10题明确无法回答。助理逐题核对不是用户人工标注，也不构成独立第三方测评。

首轮发现应用校验问题：站点查询的未使用参数被模型省略，导致HTTP500；有效的 `[S1, S2]` 组合引用被单引用格式校验拦截。修正后复用已保存的模型响应回归，50题不再出现HTTP500。原始失败结果保留，不能将修正后的结果描述为首轮成功率。

自动48/50仅表示检索结果与参考记录的一致性加引用形式检查。香港、九龙各有两个原始站点ID，模型列出两个ID，而单ID参考只保留其中之一，因此两题被严格匹配判为不一致；阅读答案后这两题本身并非事实错误。另一方面，自动校验没有识别以下生成错误：

- T006把“站点编号”理解为另一个站点代码概念，出现不必要的拒答。
- T018把八达通扩展成“八达通/电子支付”，又把特定OD票价说成通用票价；这些解释没有原文支持。
- T037—T040对两跳记录解释不完整，遗漏返回起点的路径，或把两跳查询答成直接相邻站点。

按保留上述6题为错误、接受两道同名多ID题的口径，助理阅读结果为44/50，即88%。这说明数据库行正确、引用存在，都不能代替答案语义核对。当前页面保留实际记录供复核，不把生成文字当作官方出行承诺。

模型回归平均端到端耗时约1.469秒，其中33题生成使用缓存；首轮均值约2.931秒。受控查询检查均值约0.137秒，但测试路径、调用内容和缓存情况不同，不能据此推出不公平的模型性能结论。模型用量见 `results/model_usage.json`，API返回成功并不证明账单为0元。

网络分析还实际执行了度数、换乘站、线路关联和三跳查询，结果见 `results/network_analysis.json`。其中保留3组最少站数与最少换乘目标得到不同结果的真实起终点。目录中的票价链、设施类别链、两跳邻接、线路交汇，加上 `queries/three_hops.cypher`，覆盖5类多跳查询。

最终复核：作业1仍为13节点/12边，作业2仍为6301节点/20777边，作业3教学图为8节点/6边、医疗图为151节点/30边。数量均与作业4开始时一致。数量一致是保护检查的一部分，不替代全部属性的逐项快照校验。

### 作业要求对照

下表依据用户提供的PPT第6页指标核对，未直接读取课程PPT原件。数量沿用仓库已有审计和实验记录，本轮未重新查询云端。

|指标|基本 / 鼓励要求|已有记录与边界|
|---|---|---|
|原始业务记录|500 / 2,000|19,087行中有3行全空；排除后19,084条，含历史及待隔离记录|
|实体类型|3 / 5|8类|
|关系类型|3 / 5|9类|
|有效节点|300 / 1,000|14,649；含真实票价记录节点|
|有效关系|500 / 2,000|32,016；具体类别见数据审计|
|典型Cypher|5 / 10|10类受控查询模板|
|多跳查询|2 / 5|票价链、设施类别链、两跳邻接、线路交汇、三跳查询|
|业务测试问题|30 / 50|已有50题逐题结果；模型答案阅读核对44/50，不等于全部正确|
|场景约束|2 / 3|B、C、E均有实现，完整性限制见下表|

|场景|实际实现|仍有的限制|
|---|---|---|
|B 动态知识图谱|4类节点的结构化维护、版本匹配、逻辑停用/恢复、关系增量接口、审计日志|新关系完整生命周期未验证；自动定时月度更新、巴士维护不在验证范围|
|C 对话式工作台|按账号/会话保存历史，显式指代词继承实体，展示问答证据及独立邻域图|不是任意复杂上下文理解；图谱需按所选起点主动读取，不随每轮答案自动联动|
|E 高可信问答|受控查询、原始记录与文件哈希、生成引用校验、无依据拒答|引用编号有效不保证语义正确；仍保留6道阅读核对未通过案例|

### 主要接口

除注册、登录与首页外，业务接口需有效会话Cookie；管理员维护还需角色校验。完整请求结构以运行服务的 `/docs` 为准。

|接口|用途|
|---|---|
|`POST /api/register`、`POST /api/login`、`POST /api/logout`|注册、建立会话、退出|
|`GET /api/me`、`GET /api/status`|身份、实际数据库节点数及模型开关|
|`GET /api/stations`|加载当前有效站点|
|`GET /api/route?source=…&target=…&objective=stops`|最少站间数；`transfers` 为最少换乘|
|`GET /api/fares?source=…&target=…`|完整OD票价及来源|
|`GET /api/facilities?station=…`|车站设施、位置与记录证据|
|`GET /api/graph?station=…`|车站邻域子图|
|`POST /api/chat`、`GET /api/history?conversation=…`|问答与当前用户历史|
|`POST /api/admin/knowledge`、`GET /api/admin/versions`|节点维护和版本审计|

## 7. 截图、演示与已知限制

本轮按用户要求暂不处理截图与视频，不将其标记为已交付。后续建议补录一个2—3分钟的视频：登录 → 数据库状态 → 香港站至机场的两种路径 → 起终点票价 → 朗屏设施 → GraphRAG问答与来源 → 不支持问题拒答 → 管理员版本审计。对应关键页面可以顺手保留5—6张截图。

证据不足的站外步行连接没有推断；同名站点的不同票务ID尚未合并；设施不保证实时可用；模型输出仍可能错误。增量新增关系只有校验与重复拒绝得到实际验证。上述内容是本项目的限制，不作为已完成的效果宣称。截图和视频尚缺，提交课程作业前应补齐。

## 8. 目录与实验总结

```text
tugraph-homework4/
├── README.md                 # 实验报告与复现说明
├── data/raw/                 # 11份官方CSV与字典ZIP
├── data/processed/           # 节点、关系、清洗输出及隔离记录
├── schema/                   # 实际TuGraph Schema快照
├── scripts/                  # 下载、预处理、导入、管理员创建
├── backend/                  # FastAPI、账号、检索与维护
├── frontend/                 # 无构建步骤的原生HTML/CSS/JavaScript页面
├── graphrag/                 # 查询规划、证据组织、模型生成
├── queries/                  # 受控Cypher模板及多跳查询
├── algorithms/               # 带到达线路状态的路径搜索
├── tests/                    # 目前为占位目录，未提供自动回归脚本
├── results/                  # 已有数据审计与逐题实验结果
├── screenshots/              # 待补录真实运行截图
├── logs/                     # 导入记录；private子目录不提交
├── docs/official_dictionary/ # 官方字段字典
├── prompts/                  # 提示词相关文件
├── requirements.txt
├── .env.example
└── .gitignore
```

本实验的主要工作是把分散的路线、票价和设施表转成可关联、带证据的图数据，并通过受控查询将其用于实际业务。路径规划的关键在于把到达线路纳入搜索状态，否则按车站去重会丢失换乘成本。问答实验也表明，数据库返回正确、引用编号合法，并不足以证明最终答案正确，因此保留失败题和逐题结果比只报告自动通过率更有解释力。

目前已有记录证明了核心链路的可行性，但不能据此宣称全部课程交付完成：仍缺截图与视频，新增界面尚待用户运行验收，自动回归脚本未提供，部分生成答案和增量维护场景仍有缺口。本轮只修改前端与README，未重新下载数据、导入TuGraph、调用模型、运行测试或编译项目。

提交前需由实际操作者复核 `.env`、私有日志、账号库和模型缓存未被跟踪，确认原始数据适用条款，并检查README相对链接。Git提交与推送应在用户确认具体变更后进行；本文不预先宣称远端已更新。

## 9. 参考资料

除前述官方数据来源外，数据字段说明以 `docs/official_dictionary/` 中港铁发布的数据字典为准；课程要求依据《专业综合实践-实验4-面向实际业务场景的 GraphRAG 智能应用系统设计与实现》课件。模型费用控制依据[百炼免费额度与用完即停说明](https://help.aliyun.com/zh/model-studio/new-free-quota)。本报告围绕实际运行结果记录，不预设模型效果。
