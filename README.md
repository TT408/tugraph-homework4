# 基于 TuGraph 与 GraphRAG 的城市轨道交通智能出行与路径规划系统

本项目面向香港轨道交通出行，使用港铁公开的路线、票价与无障碍设施数据，自行构建领域知识图谱，并在独立 TuGraph 图项目 `mtr_transport_homework4` 中存储和检索。系统以 FastAPI 提供接口，以 Web 页面提供路线比较、票价与设施查询、自然语言问答和知识维护。

项目已有真实图导入、模型问答及业务回归记录。本文按《专业综合实践-实验4-面向实际业务场景的 GraphRAG 智能应用系统设计与实现》课件整理，区分已实现功能、实际测试结果和未完成交付项。最近一次问答回归完成于2026年12月17日；该轮没有请求在线模型，不能替代更新后版本的 GraphRAG 生成效果评价。截图与演示视频尚未补齐。

## 1. 项目背景与业务需求

乘客需要的通常是“从哪里到哪里、怎么换乘、票价怎样、车站配置了哪些设施”，而不是孤立的站点介绍。路线、票价和设施分散在不同文件中，且同名车站可能具有不同票务ID，直接按名称查询容易得到不完整结果。

本系统将原始表中的线路、站点、票价、设施及巴士服务关联起来，提供以下业务：

- 比较最少站间数与最少换乘的铁路路线，展示途经站、线路和换乘站。
- 按完整起终点查询票价，保留乘客类别与支付方式，查询指定站点的设施配置。
- 将自然语言问题转成受控图查询，展示记录、查询语句和来源；在启用模型时，依据图检索证据生成答案。
- 为普通用户保存会话，为管理员提供版本化知识维护和审计。

官方数据没有可靠运行时间或设施实时状态，因此最少站间数不等于耗时最短，配置了设施也不等于当前可用或全程无障碍。系统不作这些超出数据的承诺。

## 2. 系统架构与实现分工

```mermaid
flowchart TD
    U[Web页面：出行、问答、图谱、维护] --> API[FastAPI / backend]
    API --> AUTH[账号、会话与权限]
    AUTH --> SQL[(本地SQLite：账号、历史、审计)]
    API --> RES[实体解析与意图识别]
    RES --> RULE[规则计划]
    RES --> PLAN[Schema感知模型计划]
    RULE --> Q[受控Cypher检索目录]
    PLAN --> Q
    Q --> TG[(TuGraph：mtr_transport_homework4)]
    TG --> RET[实际实体、关系、路径与记录证据]
    RET --> PATH[本地路径搜索]
    RET --> RAG[证据上下文与模型生成]
    RET --> BASE[规则摘要]
    PATH --> BASE
    PATH --> RAG
    BASE --> API
    RAG --> API
```

交通知识存储在 TuGraph，SQLite 只存账号、会话及维护审计。`backend/db.py` 使用 Bolt 协议访问专用图；依赖中的 `neo4j` 是 Python 协议客户端，不表示系统使用 Neo4j 数据库。

前端采用原生 HTML、CSS 和 JavaScript，不需要 Node 构建步骤。`backend/understanding.py` 负责站名解析和常见意图；`backend/chat_service.py` 负责业务检索及规则摘要；`algorithms/routes.py` 负责路径搜索；`graphrag/` 负责受控模型计划、证据组织和生成。用户不能通过聊天直接提交任意 Cypher 或数据库写入。

## 3. 官方数据与预处理

### 3.1 来源与记录口径

数据来源为[香港政府资料一线：港铁线、车费和无障碍设施](https://data.gov.hk/sc-data/dataset/mtr-data-routes-fares-barrier-free-facilities)，提供机构为香港铁路有限公司，官方按月更新。原始11份 CSV 及字典 ZIP 保存在 [data/raw/](data/raw/)，官方字段字典保存在 [docs/official_dictionary/](docs/official_dictionary/)。下载链接、时间、文件长度和 SHA-256 见 [download_manifest.json](results/download_manifest.json)。

逐文件读取本地原始CSV后，共有 **19,090行数据记录（不含表头）**，其中3行全空，**非空原始业务记录为19,087条**。旧版文档曾把19,087误写为原始总行数并再次扣除3行，本版按原始文件纠正。非空记录仍包含历史记录及无法关联的记录，不能直接等同于最终有效图节点数。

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

表中“完全重复行”按原始整行统计。铁路站点表的3条全空行也产生2条重复计数，不能将空行数和重复数直接相加作为删除数。下载清单的 `records` 排除全空行，合计19,087；[data_audit.json](results/data_audit.json) 的 `records` 包含全空行，合计19,090。逐字段缺失或不可用值统计保存在同一审计文件的 `missing_or_unavailable` 中。

### 3.2 清洗、关联与证据

预处理代码为 [prepare_data.py](scripts/prepare_data.py)，主要规则如下：

1. 检查CSV列宽、空记录、缺失值和整行重复；去除前后空白并处理HTML实体，保留原始文件不覆盖。
2. 铁路、轻铁使用不同命名空间，依据官方 Station ID、Stop ID 和站点代码关联；巴士使用 `REFERENCE_ID` 关联，不能仅凭路线号码匹配。
3. 同一巴士站ID且坐标一致的不同官方名称保存为别名；其他属性冲突中止处理，不默默覆盖。
4. 票价按十进制解析，空值和不可用标记不当作零元。一个 Fare 节点对应一条可关联的OD记录，支付方式与乘客类别保存在该节点的字段中，不拆成重复节点凑规模。
5. 设施记录只有 `Y` 表示配置。`N` 记录保存在观察数据中，不导入为“有设施”的关系。
6. 隔离191条无法关联端点的票价记录、16条缺少端点的关系和3处连续重复铁路站点，见 [quarantine.json](data/processed/quarantine.json)。这些项目属于不同处理阶段，不能直接相减得到最终图规模。
7. 城际客运记录含历史有效期，保存在 [historical_intercity.json](data/processed/historical_intercity.json)，不用于当前路线和票价答案。

节点和关系保存原文件名、从1开始且不含表头的数据记录编号、文件SHA-256。关系按类别、端点及业务属性去重，并汇总证据。处理后输出为 [nodes.json](data/processed/nodes.json)、[edges.json](data/processed/edges.json) 及观察、隔离数据；当前没有额外导出清洗后的CSV。课件要求保留处理后数据，未限定格式；若按本项目最初约定的CSV交付清单验收，此项仍需补充。

### 3.3 处理后规模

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

关系合计32,016条：CONTAINS 325、NEXT_TO 603、HAS_FARE 13,663、TO_STATION 13,663、BELONGS_TO 36、HAS_FACILITY 2,031、SERVES 855、BUS_NEXT_TO 799、HAS_BUS_FARE 41。已有导入与核验记录见 [import.json](logs/import.json)、[database_counts.json](logs/database_counts.json) 和 [final_checks.json](results/final_checks.json)。2026年12月17日的实际接口回归再次读到14,649个节点；未将该轮节点计数描述为所有边及属性的重新全量核验。

## 4. 图谱 Schema 与 TuGraph 构建

### 4.1 节点和关系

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

### 4.2 导入与查询

[import_graph.py](scripts/import_graph.py) 从处理后的JSON推导属性、主键与端点约束，再向独立图建立Schema并导入。脚本只允许专用图，已有标签时停止，不自动清空、覆盖或改写其他作业图。采用TuGraph兼容的自动提交会话和批量CREATE；中断后需检查实际导入状态，不能直接删除重建。

[retrieval.json](queries/retrieval.json) 提供拓扑、站点、线路站点、OD票价、设施、巴士站序、度数、换乘站、两跳邻接和线路关联10类查询。示例核验语句如下，运行时需选择专用图：

```cypher
MATCH (n) RETURN count(n) AS vertices;
MATCH ()-[r]->() RETURN count(r) AS edges;
MATCH (l:Line)-[:CONTAINS]->(s:Station)
RETURN l.id AS line, count(s) AS stations;
MATCH (s:Station)-[:HAS_FACILITY]->(f:Facility)-[:BELONGS_TO]->(c:FacilityCategory)
RETURN s.name_zh AS station, f.name_zh AS facility, c.name_zh AS category LIMIT 20;
```

票价链、设施类别链、两跳邻接、线路交汇，以及 [three_hops.cypher](queries/three_hops.cypher) 构成5类多跳查询材料。网络分析记录见 [network_analysis.json](results/network_analysis.json)，包含出邻居数、线路交汇、三跳查询和3组两种规划目标得到不同结果的真实起终点。出邻居数反映局部连接程度，不等于客流量或全局重要性；线路共站也不意味着换乘便捷。

## 5. Text2Cypher 与 GraphRAG

### 5.1 实体理解与受控查询

站名匹配先对数据集中常见简繁体字符归一化，并匹配正式名称、英文名、站点代码和完整ID。优先选择完整站名，避免把“香港大学”拆成“香港”和“大学”。同系统同站代码的多个票务ID分别检索，显式ID保持精确；跨系统同名则要求用户澄清。此过程不合并数据库节点，也不增加跨ID换乘边。

常见路线、票价、指定站设施和港铁线路问题由规则生成计划。未被规则覆盖的问题，在full模式中交给 [planner.py](graphrag/planner.py)：读取实际TuGraph Schema和候选实体，让模型选择受控目录及参数。这里的Text2Cypher采用“意图与参数→固定模板”方式，不执行模型自由生成的Cypher。计划必须满足参数白名单、真实候选站点ID和规划目标约束，`cannot_answer` 等占位值不能充当终点。

### 5.2 检索增强生成流程

1. 接收问题、会话上下文，识别实体及可能的歧义。
2. 通过规则或Schema感知模型计划选择查询模板。
3. 在TuGraph执行查询，获取实体、关系、路径和原始记录证据。
4. 将检索行、路径、文件名、记录编号和哈希组织为上下文，分配来源编号。
5. 由 [answer.py](graphrag/answer.py) 要求模型只据上下文回答，并检查返回引用是否属于检索来源。
6. 向页面返回答案、实际Cypher、参数、记录和来源；无记录时说明不足，不编造数据。

生成上下文最多使用前30条检索行及其对应来源。原始字典PDF用于字段解释，当前未实现PDF文本或向量检索模块；本系统的主要证据是图中可回溯到官方CSV的业务记录。

`baseline` 模式直接整理检索结果，**不属于大模型生成**。`full` 模式尝试生成；模型不可用或引用不合格时，页面可展示带明确降级说明的规则摘要，不能将其标为成功的GraphRAG答案。引用编号有效只说明引用形式合法，不证明所有语义都被证据支持。

### 5.3 费用与配置边界

模型客户端使用OpenAI兼容接口，已有实验使用Qwen3.8-flash，模型名和服务地址由环境变量配置。示例配置默认关闭新模型请求；应先在账户侧确认免费额度及用完即停，再启用。`MODEL_BUDGET_CNY=0`只是预算声明，不会拦截服务端扣费，Token限制也不等于费用保证。

历史实验使用过明确授权的未核实额度例外开关，实际费用无法从聊天响应确定，记录见 [model_usage.json](results/model_usage.json)。2026年12月17日业务回归在进程环境中关闭模型新请求，未调用在线模型，磁盘`.env`没有因此改写。缓存命中也不等于新的在线调用。项目不自动充值、切换付费模型或重试额度错误。

## 6. 业务功能与B/C/E场景

### 6.1 路径、票价和设施

路径搜索读取真实 `NEXT_TO` 有向边，以“车站、到达线路”为状态。最少站间数优先比较站间数、其次比较换乘；最少换乘采用相反优先级。将到达线路纳入状态可避免按车站去重时丢失换乘成本。返回途经站、线路、换乘站及关系证据，不提供数据中不存在的分钟数。完整OD票价单独查询，不逐段加总替代。

香港站到机场的实际回归结果为香港→九龙→青衣→机场，3个站间、0次换乘；中环到金钟为1个站间、0次换乘。香港大学到机场在当前图中没有找到可用连接，系统说明数据覆盖不足；不能推断现实中无法到达。

香港站的MTR:44与MTR:39具有相同系统和站点代码，但设施记录关联在后者。自然语言查询分别读取候选，已验证返回MTR:39下20条配置；显式查询MTR:44仍保持精确，不替换为另一ID。结构化页面的站点下拉框同样保留各ID。设施查询目前按指定车站展开，尚未实现按设施反查所有车站或设施约束路径规划。

### 6.2 场景实现与限制

|所选场景|实际实现|验证范围与限制|
|---|---|---|
|B 动态知识图谱（课件第9页）|Station、Line、Fare、Facility新增、修改、逻辑停用/恢复；实体重复检查、期望版本、变更日志；关系新增接口|已有25项节点维护记录；关系重复及端点约束已检查。关系修改/删除、真实新关系的完整生命周期、批量增量导入及跨进程并发尚不完整|
|C 对话式智能工作台（第10—11页）|按账号与会话保存最近20条记录，支持显式指代与多站歧义澄清，展示来源和邻域图|多轮规则回归已通过；复杂上下文理解有限。图谱按起点手工读取，未随每轮回答自动关联；会话编号入口仍容易误填，缺少清晰的历史会话列表|
|E 高可信知识问答（第14—15页）|受控查询、原始记录与文件哈希、引用校验、无依据拒答；已有答案与检索证据的一致性阅读评价|语义阅读为助理检查，非独立人工标注；历史仍有6题未通过。预处理有冲突阻断，但面向用户的冲突提示与处理流程不完整|

管理员操作记录原值、请求属性、操作者、说明和版本。异常记为失败或不确定，不假定跨数据库操作已自动回滚。停用属于可恢复的逻辑删除，不是物理删除；新增用户记录标注为用户更新，不能冒充官方事实。普通用户无管理员维护权限。

## 7. 系统测试与结果分析

### 7.1 已有模型与业务实验

|检查范围|已有结果|证据|
|---|---|---|
|受控数据库、规则及接口检查|50/50|[integration_details.json](results/integration_details.json)|
|节点维护|25项通过，业务值已恢复|[maintenance_checks.json](results/maintenance_checks.json)|
|模型首轮自动检查|26/50|[model_details_attempt1.json](results/model_details_attempt1.json)|
|兼容修正后的自动检查|48/50|[model_details.json](results/model_details.json)|
|助理逐题语义阅读|44/50，即88%|[answer_review.json](results/answer_review.json)|
|模型多轮、关系约束及其他作业图计数保护|已有通过记录|[final_checks.json](results/final_checks.json)|

模型测试包括10题站点、10题票价、8题设施、8题路径、4题两跳查询、4题不存在的站点及6题不支持问题。逐题保存实际查询、返回行、答案和来源。40题有生成答案，10题拒答；这些结果属于已有版本实验，不能描述为最近改动后的全量重测。

首轮问题包括未使用参数被模型省略而导致HTTP500，以及合法组合引用`[S1, S2]`被校验拦截。兼容修正后复用已有模型响应回归，50题不再出现HTTP500。自动48/50只衡量检索匹配与引用形式；香港、九龙的同名多ID使两题与单ID参考不一致，但阅读核对接受其结果。与此同时，自动检查未发现以下语义问题：T006不必要拒答，T018扩展了原文没有的支付解释，T037—T040对两跳记录解释不完整。保留这6题后，阅读结果为44/50。

模型回归平均耗时约1.469秒，其中33题生成命中缓存；首轮约2.931秒。受控检查约0.137秒，但任务和缓存条件不同，不能直接据此比较模型效率。课件第15页的对比图是示例，本文没有把其中分数当作本项目结果，也没有声称完成直接LLM、文本RAG、GraphRAG的受控对比实验。

### 7.2 2026年12月17日问答回归

实际使用本地HTTP服务、普通测试账号和云端TuGraph检查13个业务场景，全部通过；另有2种错误模型计划和1个模拟网络异常检查通过。场景见 [chat_regression_cases.json](tests/chat_regression_cases.json)，请求、参数、数据库行及答案见 [chat_regression_20261217.json](results/chat_regression_20261217.json)。检查以临时交互命令执行，未提供独立执行脚本。

回归覆盖简繁体路线、完整站名、同代码多ID设施、显式ID精确查询、跨系统同名澄清、票价、线路、无依据拒答和多轮指代。错误计划及网络异常使用隔离桩，未发起外部模型请求。full模式只验证检索摘要降级行为，**不是新的模型答案质量评测**。测试后临时账号退出并停用，未修改交通图数据。浏览器视觉验收及完整历史50题重测不在该轮范围内。

用户试用还暴露了会话编号被填成问题的交互问题：接口返回格式校验错误，请求尚未进入检索。现阶段应把会话编号保持为`default`或其他合法标识；这属于页面可用性缺口，不能用后端回归通过掩盖。

### 7.3 课件规模对照

|第6页指标|基本要求|鼓励达到|已有结果|
|---|---:|---:|---|
|原始业务记录|500|2,000|19,087条非空原始记录|
|实体类型|3|5|8|
|关系类型|3|5|9|
|有效节点|300|1,000|14,649|
|有效关系|500|2,000|32,016|
|典型Cypher|5|10|10类|
|多跳查询|2|5|5类材料|
|系统测试问题|30|50|已有50题模型记录；另有13个业务回归场景|
|自选场景|2|3|选择B/C/E，实现与验证边界见第6节|

规模达到鼓励水平不代表所有场景均已完整验收。此前对其他作业图的保护检查只比较数量，不能替代每条属性的快照核验。当前项目仍需补齐下一节之后列出的提交材料和场景缺口。

## 8. 环境配置、复现与使用

### 8.1 已有TuGraph服务的日常启动

本地环境为Windows、Python 3.10。依赖固定在 [requirements.txt](requirements.txt)。以下命令供复现者执行；已有虚拟环境或`.env`时不重复创建、覆盖。真实密码和Key不得写进代码或提交记录。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# 仅在.env不存在时复制，然后在本地填写现有TuGraph连接。
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

采用已有云图时，**跳过首次导入**。保持模型新请求关闭，可只在当前PowerShell进程中设置：

```powershell
$env:MODEL_CALLS_ENABLED = 'false'
$env:USER_AUTHORIZED_UNVERIFIED_QUOTA = 'false'
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8004
```

打开 [本地页面](http://127.0.0.1:8004/)；接口文档为 [Swagger UI](http://127.0.0.1:8004/docs)。修改Python代码后需重启服务，仅刷新浏览器不会重新加载后端。服务绑定回环地址；公网部署所需HTTPS、限流和Cookie安全配置不属于当前本地演示方案。

### 8.2 首次数据准备和空图导入

只在确认使用专用空图时执行以下步骤，不能把它们当作每日启动命令：

```powershell
.\.venv\Scripts\python.exe scripts/download_data.py
.\.venv\Scripts\python.exe scripts/prepare_data.py
.\.venv\Scripts\python.exe scripts/import_graph.py --apply
.\.venv\Scripts\python.exe scripts/create_admin.py
```

下载脚本复用已存在的文件，重复运行不能证明下载了最新月度数据；新快照应先保留旧数据，再核对哈希及差异。脚本不自动解压字典ZIP，仓库已保存解压后的PDF。导入脚本遇到既有标签会停止，不自动重建已有图。管理员脚本使用隐藏密码输入，不提供默认密码。

### 8.3 配置项与登录

|变量|说明|
|---|---|
|`TUGRAPH_URI`、`TUGRAPH_USER`、`TUGRAPH_PASSWORD`|已有TuGraph服务连接，真实值只保存在本地环境|
|`TUGRAPH_GRAPH`|固定为`mtr_transport_homework4`|
|`MODEL_CALLS_ENABLED`|示例默认false；控制模型新请求|
|`FREE_QUOTA_ONLY_CONFIRMED`|账户侧免费额度及用完即停核实后才设true|
|`USER_AUTHORIZED_UNVERIFIED_QUOTA`|历史例外授权；0元预算下保持false|
|`DASHSCOPE_API_KEY`、`MODEL_NAME`、`MODEL_BASE_URL`|模型连接，未核实免费额度前不启用|
|`MODEL_BUDGET_CNY`|预算声明，不是计费拦截器|
|`MODEL_MAX_OUTPUT_TOKENS`|单次输出限制，不能代替服务端费用控制|

账号保存在被Git忽略的本地SQLite中，密码使用带盐scrypt，不保存明文。普通账号可从页面注册，用户名3—40字符、密码12—200字符；不在README公开任何已创建账号的真实密码。

登录后先加载站点。问答**第一行填问题，第二行是会话编号**，保持`default`即可；编号仅允许英文字母、数字、下划线和连字符，长度1—60。选择“智能规则问答（不调用模型）”可尝试已验证的问题：

|问题|实际回归结果|
|---|---|
|从香港站到机场怎么走？|3个站间、0次换乘，机场快线|
|从中环到金钟怎么走？|1个站间、0次换乘，港岛线|
|香港站有哪些无障碍设施？|MTR:39下20条配置记录|
|从香港到机场票价多少钱？|分支付方式和乘客字段返回官方OD记录|
|港岛线有哪些站？|线路站点列表，不声明行车顺序|

结构化路径、票价、设施和邻域图使用所选站点ID；自然语言问答有独立实体解析，两者的选站行为不应混淆。当前没有可点击的会话列表，更换编号后点击读取历史查看该账号相应会话。

### 8.4 主要接口

业务接口需要会话Cookie，管理员接口还校验角色。注册、登录和退出分别为`POST /api/register`、`/api/login`、`/api/logout`，身份为`GET /api/me`。

|接口|用途|
|---|---|
|`GET /api/status`、`GET /api/stations`|图连接状态及有效站点|
|`GET /api/route?source=…&target=…&objective=stops`|最少站间数；目标`transfers`为最少换乘|
|`GET /api/fares?source=…&target=…`|完整OD票价|
|`GET /api/facilities?station=…`|指定ID的设施记录|
|`GET /api/graph?station=…`|真实一跳邻域，示意布局而非地理位置|
|`POST /api/chat`、`GET /api/history?conversation=…`|问答和当前用户会话历史|
|`POST /api/admin/knowledge`、`GET /api/admin/versions`|节点维护和版本审计|
|`POST /api/admin/relationships`|结构化关系新增|
|`GET /api/admin/users`、`POST /api/admin/users/{user_id}`|账号查询和启停|

## 9. 交付目录与课程要求核对

```text
tugraph-homework4/
├── README.md
├── data/raw/                 # 官方CSV与字典ZIP
├── data/processed/           # JSON节点、关系、隔离与观察数据
├── schema/                   # 实际Schema快照
├── scripts/                  # 下载、预处理、导入、管理员创建
├── backend/                  # FastAPI、账号、检索、维护
├── frontend/                 # 原生Web页面
├── graphrag/                 # 模型计划、上下文、生成
├── queries/                  # 受控目录及三跳查询
├── algorithms/               # 路径搜索
├── tests/                    # JSON回归场景及结果，不含执行脚本
├── results/                  # 数据审计、历史评价、近期回归
├── screenshots/              # 当前仅占位，待补真实截图
├── logs/                     # 导入记录；private目录不提交
├── docs/official_dictionary/ # 官方字段字典PDF
├── prompts/
├── requirements.txt
├── .env.example
└── .gitignore
```

按课件第19页三项硬性要求，仓库提供了自建图谱流程、真实TuGraph存储和检索证据，以及图检索增强的模型生成代码与历史答案记录。规则摘要不作为第三项要求的替代。

按第2、5、18页，仍需完成或确认以下事项：

- 补真实运行截图及主要功能演示视频，并在报告中附操作说明。当前不能标记为已交付；“5—6张截图”是本项目原定交付计划，课件本身没有规定此张数。
- 完善B/C/E薄弱环节，验收更新后版本的模型生成。免费额度未核实前不为完成演示而擅自发起可能收费的请求。
- 将最新代码与结果提交到 [GitHub仓库](https://github.com/TT408/tugraph-homework4)，检查README、相对链接和媒体展示。本文不预先宣称最新本地变更已全部上传。
- 确认学习通选题/数据集提前登记、与同学核心数据集不重复，并将最终仓库链接提交到学习通。这些属于课程操作，不能从本地仓库证明已完成。
- 最终公开前复核敏感信息、数据使用条款和文件完整性。真实`.env`、私有账号库、模型缓存和私有运行日志不公开。

项目使用港铁官方数据及字典、TuGraph、Neo4j Python Bolt客户端、FastAPI、Uvicorn、HTTPX、python-dotenv和Qwen兼容API；依赖版本与实现位置已分别列出。数据应遵守[资料一线使用条款](https://data.gov.hk/sc/terms-and-conditions)及提供方适用条款；各开源依赖遵守其自身许可证。模型免费额度和用完即停设置参考[百炼官方说明](https://help.aliyun.com/zh/model-studio/new-free-quota)，本地开关不替代账户侧核实。

## 10. 实验总结

这次实践的核心是把分散交通表关联成有实际语义、可回溯来源的图，并让查询服务于路线、票价和设施业务。图规模主要来自真实OD票价记录，而不是人为复制。路径搜索需要保留到达线路状态；问答则需要区分正式站名、票务ID和不同系统的同名站点，不能用一次字符串命中替代实体理解。

实验中，查询记录正确与答案正确并不等价。历史自动检查达到48/50，但阅读核对仍发现6道语义问题；近期业务回归解决了具体站名解析与查询分流问题，却没有重新证明在线模型生成质量。因此保留失败结果、原始证据和验证范围，比只报告一个通过率更能解释系统目前的能力。

当前系统具备核心图谱、业务查询和问答链路，数量达到课件鼓励指标，但截图视频、场景完整性和最终提交仍有工作未完成。后续应优先完善这些可验收环节，而不是继续增加没有业务价值的节点和页面。
