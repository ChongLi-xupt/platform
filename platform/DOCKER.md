# Docker运行说明

本镜像包含Edge-FML Python移植版和PFDM-CMOEA，运行时不需要MATLAB、Git或联网。构建时需要下载基础镜像和固定版本NumPy。Windows使用Docker Desktop的Linux容器模式。

镜像为 Linux/amd64，已在 Python 3.11.17 与 NumPy 2.2.1 上验证。源码 Dockerfile 默认使用 Python 3.12。

## 从源码启动

在本目录执行：

```powershell
docker compose up -d --build
```

浏览器打开 http://localhost:8766 。查看状态与日志：

```powershell
docker compose ps
docker compose logs -f
```

在界面选择算法即可通过 Python 运行。

## 使用离线镜像

先将下载的pfdm-integrated-1.0.0.tar和compose.yaml放在本机，执行：

```powershell
docker load -i pfdm-integrated-1.0.0.tar
docker compose up -d --no-build
```

停止：`docker compose down`。再次运行`docker compose up -d --no-build`即可恢复。实验保存于edge-results命名卷，普通down不会删除数据。请勿使用down -v，除非明确要清空实验。

## 备份实验

浏览器可导出单次JSON/CSV。完整目录备份：

```powershell
docker compose cp platform:/data/runs ./runs-backup
```

如果8766端口已被占用，可将compose端口映射改为`127.0.0.1:8876:8765`，同时为服务增加环境变量`EDGE_ALLOWED_HOSTS: localhost:8876,127.0.0.1:8876`，然后重新up。默认仅向本机发布端口。

## 验证

```powershell
docker compose exec platform python -m unittest discover -s tests -v
docker compose exec platform python verify_system.py
```

第二条会创建小预算真实实验与测试导入记录，报告保存在/data/verification_report.json，与实际实验结果一起持久保存。通过docker compose cp可取出报告。

容器使用普通用户运行、带健康检查和启动中断标记。旧任务不会自动重算，重启后未完成任务标为interrupted。算法模型和评价边界见edge_fml/PORTING.md。

