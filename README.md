# 异构边缘协同优化实验平台

本系统在同一个 Web 界面中运行两项研究工作 **PFDM-CMOEA** 和 **Edge-FML**。用户可以配置场景与运行预算、启动单次实验或算法对比批次、按区域查看三维 Pareto 前沿，并导出结果。两项工作各自使用原有的优化模型，由平台统一管理任务和展示结果。

| 研究工作 | 系统中的实现 | 三个优化目标 |
| --- | --- | --- |
| PFDM-CMOEA | 直接调用本仓库的 Python 核心，使用双膜搜索与选择性迁移求解任务卸载、CPU 和带宽分配 | 加权总时延、资源消耗代理、加权安全失配 |
| Edge-FML | 通过 Python 移植版运行区域聚类、分层协同与异构解适配 | 累计设备时延、模型能耗、数据量加权安全风险 |

## 快速启动

需要 Git 和 Docker Compose。Windows 可使用 Docker Desktop 的 Linux 容器模式。

```bash
git clone https://github.com/ChongLi-xupt/platform.git
cd platform
docker compose -f platform/compose.yaml up -d --build
```

构建完成后打开 [http://localhost:8766](http://localhost:8766)。平台默认仅在本机开放，两套算法均使用 Python 执行。

```bash
# 查看服务状态
docker compose -f platform/compose.yaml ps

# 停止服务，保留实验记录
docker compose -f platform/compose.yaml down
```

也可以在仓库根目录用 Python 3.11 或 3.12 直接运行：

```bash
python -m pip install -r platform/requirements.txt
python platform/server.py --port 8766
```

容器运行记录保存在 Compose 命名卷中，直接运行时默认写入 `platform/runs/`。离线镜像、日志与备份方式见 [Docker 运行说明](platform/DOCKER.md)。

## 使用流程

### 单次实验

1. 在「单次实验」页选择 **PFDM-CMOEA** 或 **Edge-FML**，再选择场景。
2. 展开「种子与运行预算」查看或调整参数。Edge-FML 原始基准场景会自动设置区域数并锁定种群 50、5 轮协同、每轮 20 代。
3. 点击「运行实验」。可查看任务状态、打开日志或取消任务，已完成的任务可通过实验记录搜索。
4. 在「运行结果」选择区域。拖动 3D 散点图旋转，使用滚轮缩放，点击解点查看决策变量。也可填写三个目标的偏好权重，由系统从当前区域的可行解中选出方案。
5. 导出完整 **JSON** 或解集 **CSV**。系统支持导入平台 v1 JSON，并保留填写的历史来源。

PFDM-CMOEA 提供 `small_low`、`medium`、`high_heterogeneity`、`deadline_tight` 和 `security_sensitive`。Edge-FML 提供自定义场景和四套原始基准输入：

| Edge-FML 基准 | 区域数 |
| --- | ---: |
| `benchmark_small` | 5 |
| `benchmark_medium` | 10 |
| `benchmark_large` | 20 |
| `benchmark_heterogeneous` | 10 |

### 算法对比

在 [算法对比页](http://localhost:8766/comparison.html) 选择问题模型、场景和基线，再点击「运行对比」。两个模型下均可选 **MOPSO-CD、DRLOS-EMCMO、IMTCMO、IMTCMO-BS 和 MTDMS**。PFDM-CMOEA 使用仓库中的原生基线，Edge-FML 使用针对自身变量和约束适配的 Python 基线。

同一批次使用相同场景和种子配置，算法依次运行，各自保存状态、日志和结果。选择区域后可查看算法用时、HV、可行率、前沿点数，以及叠加在同一坐标系中的 3D 前沿。图例可单独显示或隐藏某个算法。每个批次使用一个搜索种子，种群和代数一致时，各算法实际执行的目标评估次数仍可能不同。

### 论文归档

[论文归档页](http://localhost:8766/original)提供两项工作的历史实验资料与来源。PFDM-CMOEA 的[原配置对比页](http://localhost:8766/original/run-comparison.html)可另行启动归档脚本，按 4 个场景、6 个算法、每个组合 10 次重复的协议运行。归档脚本沿用论文指标，系统新跑的批次使用下述平台口径。详见 [原论文实验说明](platform/RESEARCH.md)。

## 评价口径

- **可行率**按各区域最终种群中的可行个体比例计算。**HV**按最终可行非支配解集计算，使用场景先验参考点归一化。
- 系统只对模型、实际场景、目标定义、约束与参考点等口径一致的结果做直接比较。PFDM-CMOEA 的资源消耗代理和 Edge-FML 的模型能耗分别解释。
- Edge-FML 基准输入保留源文件与 SHA-256。当前运行结果来自 Python 移植及适配实现，与原 MATLAB 历史数值的逐项一致性仍待核验。

## 代码位置

| 路径 | 内容 |
| --- | --- |
| [`core/`](core/) | PFDM-CMOEA、基线和评价相关实现 |
| [`experiments/`](experiments/) | PFDM-CMOEA 实验脚本 |
| [`platform/edge_fml/`](platform/edge_fml/) | Edge-FML 的 Python 模型、优化器和基线 |
| [`platform/web/`](platform/web/) | 单次实验、算法对比、三维前沿和论文归档界面 |
| [`platform/server.py`](platform/server.py) · [`platform/worker.py`](platform/worker.py) | Web API、任务管理与算法执行 |
| [`platform/compose.yaml`](platform/compose.yaml) | Docker Compose 配置 |
| [`extensions/Edge-FML/`](extensions/Edge-FML/) | 用于核对的 Edge-FML MATLAB 参考源码 |

[平台实现说明](platform/INTEGRATION.md) · [API 与结果格式](platform/API.md) · [MIT 许可](LICENSE)

原始项目：[PFDM-CMOEA](https://github.com/ChongLi-xupt/PFDM-CMOEA) · [Edge-FML](https://github.com/ChongLi-xupt/Edge-FML)
