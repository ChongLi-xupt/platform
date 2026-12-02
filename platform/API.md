# 本机平台接口与结果契约

地址默认http://127.0.0.1:8765。接口使用UTF-8 JSON，POST限制20MB，非法输入返回400，不存在返回404。无远程身份系统，服务只绑定loopback并拒绝跨来源写请求。返回的错误通过error字段传递。

| 方法与路径 | 输入 | 输出 |
|---|---|---|
| GET /api/environment | 无 | Python版本、Python算法列表、算法场景表 |
| GET /api/jobs | 无 | 按创建时间倒序的任务 |
| POST /api/jobs | 配置对象 | id、状态、配置；运行中拒绝第二个任务 |
| GET /api/jobs/{id} | 无 | 任务记录和实际墙钟耗时 |
| POST /api/jobs/{id}/cancel | {} | 已取消记录，结束进程树 |
| GET /api/jobs/{id}/result | 无 | v1完整结果 |
| GET /api/jobs/{id}/log | 无 | 日志末尾30000字符 |
| GET /api/jobs/{id}/export | 无 | 附件形式完整JSON |
| GET /api/jobs/{id}/csv | 无 | 区域、目标、可行性、决策JSON的CSV |
| POST /api/jobs/{id}/recommend | region_id、weights三个非负数 | 可行方案、归一化边界、选择分数；无解返回null |
| POST /api/import | source非空、result平台结果对象 | 历史导入任务；不支持直接猜测上游任意JSON格式 |
| POST /api/compare | ids数组，2—10项 | 同口径结果；口径不一致返回400 |

配置字段：algorithm、implementation、scenario、seed、scenario_seed、population、generations、rounds、regions。implementation可省略，保留该字段以兼容旧的Python客户端，仅接受python。不允许未知字段。默认Python方法medium、搜索种子42、场景种子123、种群20、5代；默认Edge方法moderate、6区域、2轮。population作用于PFDM与Edge Python。rounds及regions只作用于Edge。PFDM的膜总容量与population相等，其他算法参数保留上游构造器默认值。因此此入口是系统验证入口，不默认等价于原稿200代80种群的实验协议。

结果schema_version=1，包含algorithm、config、metadata、regions、scenario、algorithm_seconds、worker_seconds、provenance。metadata必须记录algorithm_version、model_id、scenario_hash、三个objectives的name/unit、reference_points和hv_policy。Python另保存normalization_bounds、source_sha256、feasibility及front_policy。scenario_hash基于实际实例字段，不仅是场景名。

regions每项含region_id、metrics、history、solutions。每个解含id、三维有限objectives、布尔feasible、decisions对象和约束违反信息。PFDM解集为最终种群的可行非支配集，其种群FR独立计算；界面不以可行解集天然100%的比例冒充种群FR。历史导入信任显式提供的可行性标记，并标注来源；它不证明原算法可行性。

比较签名覆盖模型、实例、目标单位、参考点、归一化边界、HV策略、可行性定义和解集定义。当前平台不提供不同模型间的归一化排名，也不自动合并区域解为同一个全局Pareto集。偏好选择仅用于单个区域。

文件写入采用临时文件后替换，状态与结果保存在runs/{id}。失败日志保留；重启将旧运行记录标为interrupted。无断点恢复、网络部署和多用户调度。算法运行上限两小时。完整版本来源保留在vendor仓库及论文证据清单。

## Python移植扩展

Edge-FML使用Python运行。运行模块为edge_fml.runner，model_id为edge-fml-python-native-objectives-v1。完整结果新增clusters、communication_bytes与round_trace，后者包含各轮适配次数、真实来源区域、模拟有效载荷及整数门限摘要恢复信息。隐私与原模型局限见edge_fml/PORTING.md。三维HV为标准精确盒并集归一化值，与PFDM原生代理分开。旧MATLAB历史结果保留原标识，不能直接混算。
