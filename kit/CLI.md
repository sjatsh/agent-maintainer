# 可选的单机队列

需要 Python 3.9+ 和标准库 sqlite3。以下命令均从目标项目根目录运行。先核对项目规则。脚本不读写业务文件、不调用模型，不接触网络。doctor 只检查工作流输入，demo 使用临时数据库和虚构角色。

```sh
python3 .maintainer/run.py doctor
python3 .maintainer/run.py demo
python3 .maintainer/run.py prompt intake
python3 .maintainer/run.py prompt work
python3 .maintainer/run.py prompt review
python3 .maintainer/run.py prompt retro
```

下面是一张演示卡，会写本地队列。用实际项目时换成真实 ID、身份、证据和版本，每一步由对应角色在满足条件后单独执行。切勿把外部反馈拼进命令。自建程序请传参数数组并禁用 shell。

```sh
python3 .maintainer/run.py add docs-17 '安装页的示例链接失效'
python3 .maintainer/run.py move docs-17 1 READY lead '项目已允许修改文档，验收为目标文件存在'
python3 .maintainer/run.py move docs-17 2 ACTIVE editor '已认领，基线 v1'
python3 .maintainer/run.py move docs-17 3 REVIEW editor '卡片 17，旧路径失败，新路径通过' --candidate v2
python3 .maintainer/run.py move docs-17 4 ACCEPTED peer '复查 v2 的对应链接和相邻路径通过' --candidate v2
python3 .maintainer/run.py move docs-17 5 CLOSED lead '本地交付已核实，无需上线' --candidate v2
python3 .maintainer/run.py show docs-17
python3 .maintainer/run.py list
python3 .maintainer/run.py lesson docs-link 2026-01-01 'docs-17'
```

- **幂等与并发**。同一键与摘要可重复 add，不同摘要须人工归并。move 的数字是当前 rev，每次转换加一，旧版本失败时重新 show。已 ACTIVE 的任务只有当前负责人能提交或报告阻塞。审查退回 ACTIVE 保留原作者，清空候选版本。失联先确认原会话已停止，由协调者记录恢复依据并使用原负责人标识转 BLOCKED，再回 READY。禁止冒充独立审查。
- **存储边界**。数据库为 .maintainer/local/queue.sqlite，默认 Git 忽略。只存脱敏摘要和卡片引用，对原始证据用项目批准的位置。使用同一台机器上的同一份脚本与本地数据库才能互斥。多个工作副本由协调者操作同一队列。跨机器请用支持唯一键、事务和版本比较的共享工单系统，勿同步 SQLite 文件或在网络盘并发打开。
- **信任边界**。状态机比较文本身份、修订号和版本字符串，不认证用户、不核实命令结果、不计算真实版本、不强制外部审批。不得拿 ACCEPTED 自动批准合并或上线。由宿主绑定真实身份、验证证据并控制外部权限。
- **复盘**。lesson 按项目日历日期计数，相同日期多条证据保留但只算一天，满三天只返回 proposal。重复提交同一条记录可重新查看统计。
