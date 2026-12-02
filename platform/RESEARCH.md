# 原论文实验

平台的「原论文实验」页面展示归档结果。PFDM-CMOEA 的文件来自第二个工作目录中的 PFDM-CMOEA_GitHub.zip，包含对比、消融和敏感性结果。清单记录了压缩包和各文件的 SHA-256。页面中的 Edge-FML 表格取自投稿修改稿的原始表格。

也可以在原配置对比页点击「启动完整对比」。在容器中重跑 PFDM-CMOEA 的归档对比脚本，输出写入一个新的持久卷目录。

```powershell
docker compose exec platform python run_research.py comparison /data/pfdm-comparison-01
docker compose cp platform:/data/pfdm-comparison-01/results/comparison ./pfdm-comparison-01
```

也可以使用 `ablation` 执行归档内的完整消融脚本。两个入口使用归档中的核心代码、场景生成器、基线和实验配置。运行结果单独保存。归档的消融结果有多个版本，其中另一个 `run_ablation_final.py` 入口依赖归档中缺失的 `run_ablation_50gen.py`，因此完整消融入口仅对应实际随附的 `run_full_ablation.py`。

Edge-FML 可在首页选择四个 benchmark。系统读取从仓库固定提交的原始 MAT 解码出的区域和任务字段，保留原文件和 SHA-256。原稿配置为 5 轮、每轮 20 代、种群 50、精英上限 5。仓库基准的区域数为 5、10、20、10，与原稿表中的规模不同。当前重跑使用 Python 的 Edge-FML 和 HV 口径，原稿的基线与历史数值另行查看。
