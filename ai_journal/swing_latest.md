【AI 波段】触发：24 小时 -12.8%、72 小时 -12.2%，盘中价 52,272
日期: 2026-12-02   BTC: 58,935   趋势规则: DOWN
模型建议仓位: 20%（采样 [20]）   置信度: low
执行仓位: 25%（上次 25%）
判断: 从 25% 小幅降到 20%。这次 24 小时 -12.8% 的主因是新的密码学/量子安全恐慌（NSA 要求立即迁移后量子加密、Cloudflare CEO 称 RSA 和椭圆曲线都受影响），叠加 12 月加息 50 基点的讨论和约 11 亿美元 BTC 多头爆仓。目前没有任何 secp256k1 被破解的证据，估值也已跌到已实现价格附近，所以只小幅降低尾部风险，不清仓。
主要依据:
  [bearish/high] 价格跌到 2024 年 8 月以来最低，逼近减仓线：盘中约 52,272，24 小时 -12.8%、72 小时 -12.2%，比上次波段决策（12/03 06:09）又跌 7.7%；12/02 收盘 58,935 已比 200 日均线 71,368 低 17.4%。CoinDesk：较 UTC 零点下跌 9.8%，为 2024 年 8 月以来最低。上次设的条件是日收盘跌破 52,000 且 ETF 周流出超过 10 亿，目前只是盘中接近，还没有收盘确认。
  [neutral/medium] ETF：10 日连续流出后 12/02 小幅回流：CoinDesk：12/02 现货 BTC ETF 净流入 1.902 亿美元（IBIT +2.215 亿），结束了累计 41.8 亿美元的 10 个交易日连续流出；bitbo 数据 11/24–11/30 五日合计 -20.3 亿。12/03 当日流向未能获取。
  [neutral/medium] 衍生品：大规模多头爆仓，隐含波动飙升：CoinGlass（经 Bitcoin.com）：24 小时全市场爆仓 17.7 亿美元，其中多头 16 亿，BTC 11.3 亿；CoinDesk：24 小时 18 亿、90.2% 为多头，单小时约 8.85 亿。CoinDesk 称看跌期权需求上升、短期隐含波动率接近 80%，认为抛售可能还没结束。杠杆出清偏中性：降低后续连环爆仓风险，但波动仍高。
  [bullish/medium] 链上：价格跌破已实现价格附近：Coin Metrics 12/02 MVRV 1.116（收盘 58,935），推算已实现价格约 52,800；现价 52,272 意味着 MVRV 已在 1.0 左右，历史上属于深度低估区。CoinDesk 报 4 个休眠 17 年的钱包各移动 50 BTC（共 200 BTC），只看到标题。稳定币总量 2,803 亿美元，30 天 -4.5%。
  [bearish/medium] 宏观：12 月加息 50 基点的讨论重新出现：CoinDesk 12/03 标题称 50 基点加息讨论重新出现；具体概率未能获取。12/04 非农，12/08–09 FOMC，12/10 公布 11 月 CPI。
  [bearish/high] 事件：美国政府与 Cloudflare 的密码学警告：CoinDesk/Bitcoin.com 12/03：NSA 要求国家安全系统立即迁移到后量子密码，理由是前沿 AI 公司的未公开发现；NSA/CISA/白宫联合声明称这些发现影响部分密码学，但不构成立即且广泛的威胁。Cloudflare CEO 称应假设所有用 RSA 或椭圆曲线的系统都受影响。两篇报道都没有声称或演示 ECDSA/secp256k1 已被破解；Binance 的 Yi He 和 Coinbase 称没有立即威胁，但 Coinbase 说时间线不确定。这是难以定价的尾部风险。
  [bullish/low] 情绪：极度恐惧并出现恐慌叙事：恐惧贪婪指数 12/03 为 13，11/27 起一直在 10–19（alternative.me）；媒体普遍用“crash/plunge”，有分析师喊到 38,000（Cointribune 等）。逆向指标偏多，但新的叙事风险让它的参考价值下降。
主要风险:
  - 密码学恐慌扩大：若有可信的椭圆曲线攻击细节公开，或更多休眠旧钱包（含中本聪时期地址）大规模移动，BTC 可能出现非线性下跌
  - 跌破 50,000 后止损盘与期权对冲叠加，测试 Bitfinex 提到的 47,200 一带，甚至分析师所说的 38,000
  - 12/09 FOMC 加息 50 基点，压制所有风险资产
  - 反向风险：如果警告被证实与比特币无关、恐慌消退，从已实现价格下方的反弹可能很快，低仓位会错过
改变决定的条件:
  - 出现可信的 secp256k1/ECDSA 实际攻击证据，或早期 P2PK 地址大规模异动：降到 0%–10%
  - 日收盘跌破 48,000 且 ETF 连续流出：降到 10%–15%
  - 官方或主要研究机构澄清警告不涉及椭圆曲线、价格收回 58,000：回到 25%–30%
  - MVRV 稳定在 1 以下、资金费率转负、ETF 连续一周净流入：分批加回 25%–30%
建议 3 天后重新评估
本次由 Claude Code 定时任务决策（使用订阅额度，无 API 费用）
护栏调整:
  ! 变化 -5 个百分点小于 10，维持 25%
参考来源:
  - Bitcoin (BTC) price hits two-year low as NSA, Cloudflare warnings stoke crypto security fears (CoinDesk) https://www.coindesk.com/markets/2026/12/03/bitcoin-sinks-to-lowest-since-2024-as-nsa-and-cloudflare-warnings-stoke-cryptography-fears
  - Bitcoin Price Plunges to $52K as AI Encryption Fears Trigger $1.77B Crypto Rout (Bitcoin.com) https://news.bitcoin.com/market-updates/bitcoin-price-plunges-to-52k-as-ai-encryption-fears-trigger-1-77b-crypto-rout/
  - BTC news: Below $57,000 as 50-basis-point Fed rate hike talk returns (CoinDesk) https://coindesk.com/markets/2026/12/03/bitcoin-falls-under-usd58-000-as-50-basis-point-fed-hike-talk-resurfaces
  - Bitcoin Plunges to $52K as Long Liquidations Surpass $1 Billion (Cryptometer) https://www.cryptometer.io/news/bitcoin-plunges-to-52k-as-long-liquidations-surpass-1-billion/
  - Bitcoin Plunges to $52,000 as Fear Grips the Crypto Market (Cointribune) https://www.cointribune.com/en/bitcoin-plunges-to-52000-as-fear-grips-the-crypto-market/
  - Bitcoin Price Steadies After $8.1B Losses as Jobs Data, Fed Decision Loom: Bitfinex (Bitcoin.com) https://news.bitcoin.com/market-updates/bitcoin-price-steadies-8-1b-losses-jobs-data-fed-decision-loom-bitfinex/
