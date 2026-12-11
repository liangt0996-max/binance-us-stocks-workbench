<div align="center">

# Binance US Stocks Workbench

**自托管 · OKX 欧易风格 UI · 基于币安美股与美股期权 API 的美股量化与实盘交易工作台**

[![License: MIT](https://img.shields.io/badge/License-MIT-00B87C?style=flat-square)](./LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Node 20+](https://img.shields.io/badge/Node.js-20+-339933?style=flat-square&logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev/)
[![Polars 1.44](https://img.shields.io/badge/Polars-1.44-000000?style=flat-square)](./backend/pyproject.toml)

</div>

---

## 核心特性

### 1. 币安美股正股 / ETF & 美股期权实盘交易台 (`/trade`)
- **美股正股 / ETF (`/sapi/v1/equity/*`)**：
  - 支持 7,000+ 美股与 ETF 搜索、最优买一/卖一实时盘口、USDC 结算、零佣金、碎股下单。
  - 完整遵循币安下单参数矩阵：`BUY LIMIT`、`BUY MARKET (USDC notional)`、`SELL LIMIT`、`SELL MARKET (quantity)`，支持 `RTH`（常规盘）/ `EXTENDED`（盘前盘后）/ `24H`（24×5 夜盘）、`DAY` / `GTC`、资金钱包 (`CARD`) / 现货钱包 (`MAIN`) 与自动代币化 (`tokenize`)。
  - 支持挂单管理、单笔撤单、一键全部撤单、30 天历史订单与逐笔成交查询、免责声明签署。
- **美股期权 (`/sapi/v1/equity/option/*`)**：
  - **T 型期权链（Calls | Strike | Puts）**：自动融合币安可交易期权合约与 `yfinance` 实时报价、隐含波动率 (IV%) 与未平仓量 (OI)。
  - 支持 `BUY_TO_OPEN` / `SELL_TO_CLOSE` / `SELL_TO_OPEN` / `BUY_TO_CLOSE` 限价下单、自动估算权利金总成本、期权持仓与挂单管理、多头期权一键行权。
- **双签名与安全存储**：支持 **HMAC-SHA256** 与 **Ed25519 (PEM)** 两种币安官方 SAPI 签名方式，凭据仅保存在本地 `data/user_data/secrets.json`（`0600` 权限）。

### 2. 美股市场引擎 (`packages/tivelo-market-us`)
- **美东时钟 (`America/New_York`)**：自动处理夏令时（EDT/EST），精准识别盘前（04:00–09:30 ET）、常规盘 RTH（09:30–16:00 ET）、盘后（16:00–20:00 ET）与币安 24×5 夜盘。
- **美股交易规则**：T+0 当日回转交易、无涨跌停限制、1 股/碎股起步、零佣金无印花税、内置 2024–2028 年 NYSE/NASDAQ 法定休市日历。
- **核心美股宽基 ETF**：`SPY`（标普500）、`QQQ`（纳指100）、`DIA`（道琼斯）、`IWM`（罗素2000）。

### 3. 免 Key 开箱即用的混合数据源 (`us_binance_yf`)
- **历史行情与复权**：通过 `yfinance` 获取美股日 K、分钟 K、拆股/分红复权因子与期权链实时报价，无需第三方行情 API Key 即可使用。
- **实盘盘口融合**：配置币安 API Key 后自动接入币安 `/sapi/v1/equity/market/exchangeInfo` 与 `/sapi/v1/equity/market/quote` 盘口报价及 `wss://nbstream.binance.com/equity` WebSocket 流。

### 4. OKX 欧易风格专业交易终端 UI
- **OLED 纯黑高对比视觉**：`#000000` 纯黑画布、`#121212` 炭黑卡片、`1px` 极细边框、等宽数字排版、高对比胶囊按钮与极简底线 Tab。
- **默认美股绿涨红跌**：采用 `#00B87C`（绿涨）/ `#F6465D`（红跌），支持顶部一键切换回红涨绿跌。

---

## 快速开始

### 环境要求
- Python 3.11+（推荐 `uv`）
- Node.js 20+（推荐 `pnpm`）

### 本地启动
```bash
git clone https://github.com/liangt0996-max/binance-us-stocks-workbench.git
cd binance-us-stocks-workbench

# 配置访问密码（至少 6 位）
cp .env.example .env
# 编辑 .env 设置 AUTH_PASSWORD=your_password

# 一键启动前后端开发服务
./dev.sh
```

启动后：
1. 打开浏览器访问工作台，顶部看板直接展示美股四大宽基 ETF 实时行情与热门美股直达入口。
2. 点击左侧 **「币安美股」(`/trade`)** → 右上角 **「配置币安 API Key」**，填入币安 SAPI Key / Secret（或 Ed25519 私钥）即可开始实盘交易。

> **合规提示**：币安美股与美股期权 API 受司法管辖区限制，使用前请确认你的币安账号已开通美股交易权限（期权交易需先在币安 App 内完成风险问卷与知识测评）。

---

## 目录结构

```text
binance-us-stocks-workbench/
├── packages/
│   ├── tivelo-market-us/          # 美股时钟、NYSE/NASDAQ 节假日日历、T+0 与币安下单校验规则
│   ├── tivelo-data/               # Polars 列式数据存储与快照引擎
│   ├── tivelo-backtest/           # 策略回测引擎
│   └── tivelo-contracts/          # 数据与执行契约
├── backend/
│   ├── app/binance_equity/        # 币安美股正股/ETF & 期权 SAPI 客户端与 WebSocket 流
│   ├── app/api/binance_trade.py   # /api/binance/* 实盘交易与行情接口 (24 个端点)
│   ├── app/data_providers/        # us_market_provider.py (yfinance + 币安融合源)
│   └── tests/test_binance_us_workbench.py
└── frontend/
    ├── src/pages/BinanceTrade.tsx # 币安美股正股/ETF + T型期权链实盘交易台
    ├── src/components/dashboard/USMarketOverviewStrip.tsx
    ├── src/lib/binanceApi.ts
    └── src/lib/colorScheme.ts     # 绿涨红跌 / 红涨绿跌一键切换
```

---

## 运行测试与构建

```bash
# 后端单元测试
cd backend && uv run pytest tests/test_binance_us_workbench.py -v

# 前端类型检查与生产构建
cd frontend && pnpm build
```

---

## 致谢与许可

本项目基于 MIT 开源项目 [shy3130/tick-stock-panel](https://github.com/shy3130/tick-stock-panel) 进行深度美股化与币安实盘交易改造，遵循 [MIT License](./LICENSE)。

> 本项目仅用于量化研究与交易工具开发，不构成任何投资建议。实盘交易请充分评估市场与期权风险。
