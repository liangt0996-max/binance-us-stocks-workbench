# 《动量江湖》69 个经典动量因子包使用说明

本压缩包为《动量江湖：93个币圈动量因子图鉴》配套的经典与衍生动量因子合集。
全部因子均已统一重构为**标准单文件框架规范**（同时包含 `signal` 与 `signal_multi_params` 入口，不污染 `df` 临时列），**仅依赖 `numpy` 与 `pandas`**，无需安装 `TA-Lib` 或任何额外扩展模块；同时已彻底剔除排序完全等价的重复项以及与过去分享会官方因子等价冲突的因子。

## 目录结构（共 69 个互不重复的独立因子）

1. **`factors/`（64 个，开箱即用）**
   - 纯 OHLCV 行情单币因子，直接复制进框架的 `factors/` 目录即可运行。
2. **`factors_need_btc_close/`（4 个，需注入 BTC 基准列）**
   - `ClassicBTCAlpha.py`、`ClassicBTCBetaResidual.py`、`ClassicBTCLeadLag.py`、`ClassicBTCRatioBias.py`
   - 使用前需在单币行情 `df` 中提供 `btc_close` 列（同期 BTC 收盘价）。
3. **`sections/`（1 个，截面因子）**
   - `ClassicTwoRiskResidual.py`：剥离 BTC + ETH 双大盘暴露的残差收益截面因子，直接放入框架 `sections/` 目录即可。

## 已剔除项说明（共 17 个未打包）

- **官方分享会及内部参考因子（6 个）**：文中提到的 `官方动量1/2/3`、`官方VWAP动量`（含等价入口）及内部对照因子，均按约定未打包；
- **原框架自带或带分享会版权声明的文件（8 个）**：未重复打包，包内已提供干净的经典开源等价实现（如 `ClassicROC`、`ClassicCCI`、`ClassicStochK`、`ClassicBias` 等）；
- **依赖本地私有赛道标签表的截面因子（3 个）**：`ClassicSectorResidual/Return/Rotation`，因依赖外部不可获取的私有赛道快照表，为防报错未打包。
