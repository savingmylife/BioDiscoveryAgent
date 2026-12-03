# 真实 H5AD 转 Seurat RDS 与 V2 集成测试

输入为 example/covid19.h5ad。完整 Seurat 对象、转换与核验脚本、V2 工作区均存放在新目录 outputs/v2-example-rds-01。转换前后 H5AD 的 SHA-256 一致。RDS 大小为 202,663,235 字节。[完整 RDS](../../outputs/v2-example-rds-01/covid19.rds) · [哈希和对照结果](../../outputs/v2-example-rds-01/v2-check.json)

## 转换和读回

在独立 Conda 前缀 /tmp/bda-seurat-r 中使用 R 4.5.3、SeuratObject 5.4.0、Matrix 1.7.6 和 hdf5r 1.3.16。检查了本地构造函数签名、HDF5 编码与稀疏索引顺序。原文件两张 CSR 矩阵形状相同，细胞和基因索引唯一，raw.var 与 var 的特征顺序一致。把整数值 raw.X 映射到 RNA counts，把小数值 X 映射到 RNA data。直接使用稀疏指针表示转置后的特征 × 细胞矩阵，未对表达值再归一化。

在新文件上执行 readRDS 和 validObject 后，逐块核对两层的全部指针、索引和值，每层 42,956,930 个稀疏条目。核对全部 44,721 个细胞和 24,505 个基因的顺序、37 列 obs、6 列 var、5 列 raw.var 和 7 项 uns，以及原有 50 维 PCA 和二维 UMAP 的所有坐标。原始分类水平值保存在 misc$h5ad。验证通过后才发布最终文件。[转换及核验脚本](../../outputs/v2-example-rds-01/convert_verify.R) · [转换核验结果](../../outputs/v2-example-rds-01/conversion-check.json)

## 真实数据上的研究循环

以原设计中的 donor_field、group_field、case、control 映射 V2 的实验单位、组别和比较方向。统计范围为所有捕获细胞。源设计没有指定批次或确认供者独立性，两者均按未知处理。使用项目离线驱动、真实 LangGraph 和项目专用 IRkernel，对转换后的完整 Seurat 对象运行 V2。用 Python 从源 H5AD 直接按供者计算，逐项核对报告引用的 R 产物。供者数完全匹配，两组均值及其差值的绝对误差均小于 1e-9。

| 组别 | 观察细胞数 | 供者数 | 每位供者平均观察细胞数 |
| --- | ---: | ---: | ---: |
| normal | 16,627 | 6 | 2,771.17 |
| COVID-19 | 28,094 | 7 | 4,013.43 |

工程测试通过。样本内观察差值为 +1,242.26 个细胞/供者。对组别归因的评审状态为 INSUFFICIENT_DATA。此次范围为转换保真和 V2 对真实 Seurat 元数据的读取、计算、证据和报告。离线驱动运行 4 轮，Notebook 3 个 cell 均成功并通过 nbformat 校验。无外部模型调用。[V2 报告](../../outputs/v2-example-rds-01/offline-run/report.md) · [Notebook](../../outputs/v2-example-rds-01/offline-run/research.ipynb)

本次从仓库根目录运行的两条主命令如下。脚本保护已有输出；重测需使用新的工作目录和目标文件名。JUPYTER_PATH 引用本次专用的 kernelspec，运行内核需要允许本地套接字。

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 /tmp/bda-seurat-r/bin/Rscript --vanilla \
  outputs/v2-example-rds-01/convert_verify.R example/covid19.h5ad \
  outputs/v2-example-rds-01/covid19.rds outputs/v2-example-rds-01/conversion-check.json
JUPYTER_PATH="$PWD/outputs/v2-example-rds-01/jupyter" PYTHONPATH="$PWD" \
  /tmp/bda-v2-dev-env/bin/python outputs/v2-example-rds-01/test_run.py
```
