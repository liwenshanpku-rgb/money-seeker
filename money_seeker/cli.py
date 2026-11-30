"""命令行入口：python -m money_seeker {fetch,backtest} ..."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import data
from .metrics import summarize
from .strategy import GridConfig, buy_and_hold, run_grid_backtest


def plot_equity(*args, **kwargs):
    """画图时才加载 matplotlib，不画图的命令（例如定时任务里的 ai-record）不受图形库环境影响。"""
    from .plot import plot_equity as plot

    return plot(*args, **kwargs)


def _cmd_fetch(args: argparse.Namespace) -> None:
    df = data.fetch_binance_daily(args.symbol, args.start, args.end)
    path = data.save_csv(df, Path(args.data_dir) / f"{args.symbol.upper()}_1d.csv")
    print(f"已保存 {len(df)} 根日线 -> {path}  ({df.index[0].date()} ~ {df.index[-1].date()})")


def _load(args: argparse.Namespace):
    if args.demo:
        return data.synthetic_daily(), "DEMO"
    if args.csv:
        df = data.load_csv(args.csv).loc[args.start : args.end]
        return df, Path(args.csv).stem
    df = data.load_or_fetch(args.symbol, args.start, args.end, args.data_dir, args.refresh)
    return df, args.symbol.upper()


def _fmt(stats: dict) -> str:
    pct = {"total_return", "annual_return", "annual_volatility", "max_drawdown"}
    lines = []
    for k, v in stats.items():
        if k in pct:
            v = f"{v:.2%}"
        elif isinstance(v, float):
            v = f"{v:,.4f}" if k == "sharpe" else f"{v:,.2f}"
        lines.append(f"  {k:<18}{v}")
    return "\n".join(lines)


def _cmd_backtest(args: argparse.Namespace) -> None:
    df, name = _load(args)
    if df.empty:
        raise SystemExit("所选区间内没有数据")

    # 未指定区间时，以首日开盘价上下 range_pct 作为网格区间（避免使用未来数据）
    p0 = float(df["open"].iloc[0])
    lower = args.lower or p0 * (1 - args.range_pct)
    upper = args.upper or p0 * (1 + args.range_pct)
    config = GridConfig(
        lower=lower,
        upper=upper,
        n_grids=args.grids,
        capital=args.capital,
        fee_rate=args.fee,
        geometric=args.geometric,
        stop_low=args.stop_low,
        stop_high=args.stop_high,
    )
    result = run_grid_backtest(df, config)
    bench = buy_and_hold(df, args.capital, args.fee)

    grid_stats = summarize(result.equity, args.risk_free)
    grid_stats["trades"] = len(result.trades)
    grid_stats["round_trips"] = int((result.trades["side"] == "sell").sum())
    bench_stats = summarize(bench, args.risk_free)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    result.equity.to_frame().join(bench).to_csv(out / f"{name}_equity.csv")
    result.trades.to_csv(out / f"{name}_trades.csv", index=False)
    (out / f"{name}_stats.json").write_text(
        json.dumps({"config": vars(config), "grid": grid_stats, "buy_and_hold": bench_stats},
                   indent=2, ensure_ascii=False)
    )
    png = plot_equity(
        {"grid": result.equity, "buy & hold": bench},
        out / f"{name}_equity.png",
        title=f"{name} grid [{lower:,.2f}, {upper:,.2f}] x {args.grids}  "
        f"Sharpe {grid_stats['sharpe']:.2f}",
        levels=(lower, upper),
        price=df["close"],
    )

    print(f"== {name} 网格区间 [{lower:,.2f}, {upper:,.2f}]，{args.grids} 格，"
          f"{'等比' if args.geometric else '等差'}")
    if result.stats.get("stopped_at") is not None:
        print(f"止损触发：{result.stats['stopped_at']}，之后全部持有现金")
    print("网格策略:\n" + _fmt(grid_stats))
    print("买入持有基准:\n" + _fmt(bench_stats))
    print(f"输出目录: {out.resolve()}  (收益曲线图 {png.name})")


def _cmd_grid_plan(args: argparse.Namespace) -> None:
    from .strategy import grid_plan

    config = GridConfig(lower=args.lower, upper=args.upper, n_grids=args.grids, capital=args.capital,
                        fee_rate=args.fee, geometric=True, stop_low=args.stop_low, stop_high=args.stop_high)
    plan = grid_plan(config, args.price)
    if args.price < args.lower or args.price > args.upper:
        print(f"! 当前价 {args.price:,.0f} 不在区间 [{args.lower:,.0f}, {args.upper:,.0f}] 内："
              "价格在区间下方时开网格等于立即满仓，在上方时只会挂买单。建议等价格回到区间并横盘后再开。")
    with pd.option_context("display.float_format", "{:,.6g}".format, "display.width", 160):
        print(plan.to_string(index=False))
    buy_now = plan[plan["buy_price"] > args.price]
    print(f"\n现在需要按市价买入 {buy_now['qty'].sum():.6f} BTC（约 {(buy_now['qty'] * args.price).sum():,.0f} USD）；"
          f"每格间距约 {plan['spacing_pct'].mean():.2%}，一买一卖手续费约 {2 * args.fee:.2%}。")
    if args.stop_low or args.stop_high:
        print(f"止损：日收盘价跌破 {args.stop_low or '-'} 或涨破 {args.stop_high or '-'}，撤掉全部挂单并卖出全部网格持仓，之后不自动重开。")
    print("网格的每次卖出都是短期资本利得；只用 BTC 仓位里的一小部分。")


def _cmd_research(args: argparse.Namespace) -> None:
    from .research import best_equities, run_research

    assets = [a.lower() for a in args.assets]
    daily = {a: data.load_or_fetch_coinmetrics(a, args.data_dir, args.refresh) for a in assets}
    is_period = (args.is_start, args.is_end)
    oos_period = (args.oos_start, args.oos_end)
    table = run_research(daily, assets[0], is_period, oos_period)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "research_table.csv", index=False)
    for freq in ("D", "W"):
        for a in assets:
            curves = best_equities(daily, table, a, oos_period, freq)
            plot_equity(curves, out / f"research_{freq}_{a}.png",
                        title=f"{a.upper()} out-of-sample {args.oos_start} ~ "
                        f"{args.oos_end or 'latest'} ({'daily' if freq == 'D' else 'weekly'} bars)")
    with pd.option_context("display.width", 250, "display.max_columns", 30,
                           "display.precision", 3):
        print(table.to_string(index=False))
    print(f"输出目录: {out.resolve()}")


def _cmd_universe(args: argparse.Namespace) -> None:
    from .universe import EXTRA_ASSETS, equal_weight_portfolio, evaluate_universe

    assets = [a.lower() for a in (args.assets or ("btc", "eth", *EXTRA_ASSETS))]
    daily = {a: data.load_or_fetch_coinmetrics(a, args.data_dir, args.refresh) for a in assets}
    table = evaluate_universe(daily, main_lookback=args.lookback,
                              periods={"oos": (args.oos_start, None), "full": (None, None)})
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "universe_table.csv", index=False)

    held_out = [a for a in assets if a not in ("btc", "eth")]  # 选参时没用过的币
    sub = table[table["asset"].isin(held_out)]
    g = sub.groupby(["period", "lookback_w"])
    summary = pd.DataFrame({
        "n": g.size(),
        "profitable": g.apply(lambda x: (x.total_ret > 0).sum()),
        "beat_bh_return": g.apply(lambda x: (x.total_ret > x.bh_total_ret).sum()),
        "beat_bh_sharpe": g.apply(lambda x: (x.sharpe > x.bh_sharpe).sum()),
        "smaller_drawdown": g.apply(lambda x: (x.max_dd > x.bh_max_dd).sum()),
        "median_sharpe": g["sharpe"].median(),
        "median_bh_sharpe": g["bh_sharpe"].median(),
        "median_placebo_pctile": g["placebo_pctile"].median(),
    })
    summary.to_csv(out / "universe_summary.csv")

    rows = []
    for name, exclude in (("held_out", ("btc", "eth")), ("held_out_ex_zec", ("btc", "eth", "zec"))):
        for start in (args.oos_start, args.long_start):
            for lb in (4, 8, 13, 26, 52):
                pf = equal_weight_portfolio(daily, lb, start, exclude=exclude)
                m, b = summarize(pf["momentum"]), summarize(pf["buy_hold"])
                rows.append({"universe": name, "start": start, "lookback_w": lb,
                             "n_assets": pf.attrs["n_assets"],
                             "total_ret": m["total_return"], "sharpe": m["sharpe"],
                             "max_dd": m["max_drawdown"], "bh_total_ret": b["total_return"],
                             "bh_sharpe": b["sharpe"], "bh_max_dd": b["max_drawdown"]})
                if lb == args.lookback:
                    plot_equity({"momentum": pf["momentum"], "buy & hold": pf["buy_hold"]},
                                out / f"universe_portfolio_{name}_{start[:4]}.png",
                                title=f"Equal-weight {pf.attrs['n_assets']} coins ({name}), "
                                f"weekly {lb}w momentum, from {start}")
    portfolio = pd.DataFrame(rows)
    portfolio.to_csv(out / "universe_portfolio.csv", index=False)

    with pd.option_context("display.width", 250, "display.max_columns", 30,
                           "display.precision", 2):
        print(summary.to_string())
        print(portfolio.to_string(index=False))
    print(f"输出目录: {out.resolve()}")


def _cmd_rotation(args: argparse.Namespace) -> None:
    from .rotation import (
        ROTATION_EXTRA_ASSETS, equal_weight_targets, placebo_pctile, price_panel, scan,
        simulate, target_weights,
    )
    from .universe import EXTRA_ASSETS

    assets = ["btc", "eth", *EXTRA_ASSETS]
    if args.universe == "42":
        assets += ROTATION_EXTRA_ASSETS
    assets = [a for a in assets if a not in args.exclude]
    daily = {a: data.load_or_fetch_coinmetrics(a, args.data_dir, args.refresh) for a in assets}
    px = price_panel(daily)
    is_period, oos_period = (args.is_start, args.is_end), (args.oos_start, None)
    tag = f"{args.universe}" + (f"_ex_{'_'.join(args.exclude)}" if args.exclude else "")

    res = scan(px, is_period, oos_period)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res.to_csv(out / f"rotation_scan_{tag}.csv", index=False)

    # 只按样本内夏普选参数
    best = res.sort_values("IS_sharpe", ascending=False).iloc[0]
    params = dict(lookback=int(best["lookback_w"]), top_k=int(best["top_k"]), filt=best["filter"])
    w = target_weights(px, **params)
    pct, rand_median = placebo_pctile(px, w, *oos_period, n=args.placebo)

    curves = {"rotation": simulate(px, w, *oos_period)["equity"],
              "equal weight all": simulate(px, equal_weight_targets(px), *oos_period)["equity"]}
    btc = px["btc"].loc[args.oos_start:]
    curves["BTC buy & hold"] = btc / btc.iloc[0]
    yearly = pd.DataFrame(curves).resample("YE").last()
    yearly = pd.concat([pd.DataFrame(1.0, index=[curves["rotation"].index[0]], columns=yearly.columns),
                        yearly]).pct_change().iloc[1:]
    yearly.index = yearly.index.year

    summary = {
        "universe": tag, "n_assets": px.shape[1], "selected_params": params,
        "IS": {k[3:]: float(best[k]) for k in best.index if k.startswith("IS_")},
        "OOS": {k[4:]: float(best[k]) for k in best.index if k.startswith("OOS_")},
        "OOS_placebo_pctile": pct, "OOS_random_median_sharpe": rand_median,
        "OOS_benchmarks": {k: summarize(v) for k, v in curves.items() if k != "rotation"},
        "OOS_grid_profitable": f"{int((res['OOS_total_ret'] > 0).sum())}/{len(res)}",
        "OOS_yearly_return": {str(y): r.to_dict() for y, r in yearly.iterrows()},
    }
    (out / f"rotation_summary_{tag}.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str))
    plot_equity(curves, out / f"rotation_{tag}.png",
                title=f"Cross-sectional momentum ({px.shape[1]} coins, {tag}), out-of-sample, "
                f"lookback={params['lookback']}w top{params['top_k']} {params['filt']}")
    print(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
    print(f"输出目录: {out.resolve()}")


def _cmd_funding(args: argparse.Namespace) -> None:
    from .funding import (
        CARRY_GRID, TIMING_FUNCS, TIMING_GRID, carry_positions, daily, daily_funding,
        load_funding, run_carry, shift_placebo, tbill_curve, timing_equity,
    )

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    is_period, oos_period = (args.is_start, args.is_end), (args.oos_start, args.oos_end)
    coins, exchanges = ("BTC", "ETH"), ("binance", "bybit", "gate")
    rates = {(c, e): load_funding(c, e, args.data_dir, args.refresh) for c in coins for e in exchanges}

    # A1. 常开期现套利：逐年收益
    rows, curves = [], {}
    for (c, e), r in rates.items():
        for nf in (0.5, 1.0):
            eq = daily(run_carry(r, carry_positions(r, None, 0.0, 0.0), notional=nf))
            yr = pd.concat([pd.Series([1.0], index=[eq.index[0] - pd.Timedelta(days=1)]),
                            eq.resample("YE").last()]).pct_change().iloc[1:]
            rows.append({"coin": c, "exchange": e, "notional": nf,
                         **{str(d.year): v for d, v in yr.items()},
                         "worst_30d": float((eq / eq.shift(30) - 1).min())})
            if nf == 1.0:
                curves[f"{c} {e}"] = eq
    pd.DataFrame(rows).to_csv(out / "funding_carry_yearly.csv", index=False)
    first = min(v.index[0] for v in curves.values())
    curves["T-bill"] = tbill_curve(pd.date_range(first, max(v.index[-1] for v in curves.values())))
    plot_equity(curves, out / "funding_carry.png",
                title="Cash-and-carry, always on, notional = 1x capital per leg")

    # A2. 条件开关 vs 常开（Binance BTC，样本内 / 样本外）
    r = rates[(args.coin, "binance")]
    rows = []
    for prm in CARRY_GRID:
        pos = carry_positions(r, **prm)
        row = {k: v for k, v in prm.items()}
        for name, (s, e) in (("IS", is_period), ("OOS", oos_period)):
            st = summarize(daily(run_carry(r.loc[s:e], pos.loc[s:e])))
            row |= {f"{name}_ann_ret": st["annual_return"], f"{name}_max_dd": st["max_drawdown"],
                    f"{name}_time_on": float(pos.loc[s:e].mean())}
        rows.append(row)
    pd.DataFrame(rows).to_csv(out / "funding_carry_grid.csv", index=False)

    # B. 资金费率择时（现货）
    closes = {c: data.load_or_fetch_coinmetrics(c.lower(), args.data_dir)["close"] for c in coins}
    fd = {c: daily_funding(rates[(c, "binance")]) for c in coins}
    rows = []
    for fam, prm in TIMING_GRID:
        row = {"family": fam, "params": json.dumps(prm)}
        for c in coins:
            for name, (s, e) in (("IS", is_period), ("OOS", oos_period)):
                st = summarize(timing_equity(closes[c], fd[c], fam, prm, s, e))
                bh = summarize(closes[c].loc[s:e])
                pos = TIMING_FUNCS[fam](fd[c], **prm).loc[s:e]
                row |= {f"{c}_{name}_ret": st["total_return"], f"{c}_{name}_sharpe": st["sharpe"],
                        f"{c}_{name}_bh_ret": bh["total_return"], f"{c}_{name}_bh_sharpe": bh["sharpe"],
                        f"{c}_{name}_exposure": float(pos.mean())}
        rows.append(row)
    timing = pd.DataFrame(rows)
    best = timing.sort_values(f"{args.coin}_IS_sharpe", ascending=False).iloc[0]
    fam, prm = best["family"], json.loads(best["params"])
    placebo = {f"{c}_{name}": shift_placebo(closes[c], TIMING_FUNCS[fam](fd[c], **prm), s, e)[0]
               for c in coins for name, (s, e) in (("IS", is_period), ("OOS", oos_period))}
    timing.to_csv(out / "funding_timing.csv", index=False)
    (out / "funding_timing_selected.json").write_text(json.dumps(
        {"family": fam, "params": prm, "placebo_pctile": placebo,
         **{k: float(v) for k, v in best.items() if k not in ("family", "params")}},
        indent=2, ensure_ascii=False))

    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.precision", 4):
        print(pd.read_csv(out / "funding_carry_yearly.csv").to_string(index=False))
        print(f"择时：样本内选出 {fam} {prm}，安慰剂分位 {placebo}")
    print(f"输出目录: {out.resolve()}")


def _cmd_onchain(args: argparse.Namespace) -> None:
    from .onchain import FAMILIES, applicable, evaluate, load_metrics, mvrv_z, positions, trade_log
    from .rotation import ROTATION_EXTRA_ASSETS
    from .universe import EXTRA_ASSETS

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    periods = {"btc": {"IS": (args.is_start, args.is_end), "OOS": (args.oos_start, None)},
               "eth": {"IS": ("2016-08-01", args.is_end), "OOS": (args.oos_start, None)}}
    m = {a: load_metrics(a, args.data_dir, args.refresh) for a in ("btc", "eth")}

    # 1. 全部信号 × 参数：BTC 样本内 / 样本外，ETH 交叉验证
    rows = []
    for fam, (_, grid, _) in FAMILIES.items():
        for prm in grid:
            row = {"family": fam, "params": json.dumps(prm)}
            for a, pers in periods.items():
                if fam == "puell" and a != "btc":
                    continue  # ETH 发行机制多次变化，Puell 倍数没有意义
                pos = positions(m[a], fam, prm)
                for name, (s, e) in pers.items():
                    if applicable(m[a], fam, s, e):
                        row |= {f"{a}_{name}_{k}": v for k, v in evaluate(m[a]["PriceUSD"], pos, s, e).items()}
            rows.append(row)
    scan = pd.DataFrame(rows)
    scan.to_csv(out / "onchain_scan.csv", index=False)
    selected = scan.loc[scan.groupby("family")["btc_IS_sharpe"].idxmax()]
    selected.to_csv(out / "onchain_selected.csv", index=False)

    # 2. 选中的 MVRV 类规则搬到其他币（2022 年至今）
    others = ("eth", *EXTRA_ASSETS, *ROTATION_EXTRA_ASSETS)
    rows = []
    for a in others:
        mm = load_metrics(a, args.data_dir, args.refresh)
        if "CapMVRVCur" not in mm or mm["CapMVRVCur"].notna().sum() < 1460 + 365:
            continue
        for fam in ("mvrv", "mvrv_z", "mvrv_z_adaptive"):
            prm = json.loads(selected.set_index("family").loc[fam, "params"])
            r = evaluate(mm["PriceUSD"], positions(mm, fam, prm), args.oos_start, None)
            rows.append({"asset": a, "family": fam, "params": json.dumps(prm), **r})
    cross = pd.DataFrame(rows)
    cross.to_csv(out / "onchain_mvrv_cross_coin.csv", index=False)

    # 3. MVRV Z 的完整交易记录，以及选中规则在 BTC 样本外的权益曲线
    best_z = json.loads(selected.set_index("family").loc["mvrv_z", "params"])
    trade_log(m["btc"], "mvrv_z", best_z, mvrv_z(m["btc"])).to_csv(out / "onchain_trades_btc_mvrv_z.csv", index=False)
    from .signals import run_positions

    px = m["btc"]["PriceUSD"].loc[args.oos_start:]
    curves = {"BTC buy & hold": px / px.iloc[0]}
    for _, r in selected.iterrows():
        pos = positions(m["btc"], r["family"], json.loads(r["params"])).reindex(px.index).ffill().fillna(0.0)
        curves[r["family"]] = run_positions(px, pos, capital=1.0, lag=1)
    plot_equity(curves, out / "onchain_btc_oos.png",
                title=f"BTC on-chain signals, out-of-sample from {args.oos_start} (params picked in-sample)")

    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.precision", 2):
        cols = ["family", "params", "btc_IS_sharpe", "btc_IS_trades", "btc_OOS_total_ret",
                "btc_OOS_sharpe", "btc_OOS_max_dd", "btc_OOS_trades", "eth_OOS_total_ret", "eth_OOS_sharpe"]
        print(selected[[c for c in cols if c in selected]].to_string(index=False))
        g = cross.groupby("family")
        print(pd.DataFrame({"coins": g.size(),
                            "profitable": g.apply(lambda x: (x.total_ret > 0).sum()),
                            "beat_bh_sharpe": g.apply(lambda x: (x.sharpe > x.bh_sharpe).sum()),
                            "never_traded": g.apply(lambda x: (x.trades == 0).sum())}).to_string())
    print(f"输出目录: {out.resolve()}")


def _cmd_carry(args: argparse.Namespace) -> None:
    from . import carry as C

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    new = {v: C.load_new_funding(v, args.data_dir, args.refresh) for v in C.NEW_VENUES}
    price = {c: data.load_or_fetch_coinmetrics(c.lower(), args.data_dir)["close"] for c in ("BTC", "ETH")}

    # 1. BTC / ETH 逐段净收益：不同交易所 × 账户模式 × 空单杠杆
    segments = [("2020", "2020-01-01", "2020-12-31"), ("2021", "2021-01-01", "2021-12-31"),
                ("2022", "2022-01-01", "2022-12-31"), ("2023", "2023-01-01", "2023-12-31"),
                ("2025H2", "2025-08-21", "2025-12-31"), ("2026", "2026-01-01", "2026-12-31")]
    modes = [("unified", 1.0), ("separate", 1.0), ("separate", 2.0), ("separate", 3.0)]
    rows, curves = [], {}
    for coin in ("BTC", "ETH"):
        for venue in ("binance", "bybit", "gate", "hyperliquid"):
            old = C.old_daily(coin, venue, args.data_dir) if venue != "hyperliquid" else None
            nd = (C.new_daily(new[venue], coin + ("USDT" if venue != "hyperliquid" else ""))
                  if venue in C.NEW_VENUES else None)
            for seg, s, e in segments:
                dd = old if seg < "2024" else nd
                if dd is None or dd.loc[s:e]["coverage"].sum() < 30:
                    continue
                for mode, lev in modes:
                    if venue == "hyperliquid" and mode == "unified":
                        continue  # 现货腿在别的交易所，无法统一保证金
                    r = C.simulate_carry(dd, price[coin], venue=venue, mode=mode, leverage=lev,
                                         band=args.band, start=s, end=e)
                    label = mode if mode == "unified" else f"separate L{lev:.0f}"
                    rows.append({"coin": coin, "venue": venue, "period": seg, "mode": label,
                                 **{k: v for k, v in r.items() if k != "equity"},
                                 "excess_vs_tbill": r["net_apr"] - r["tbill_apr"],
                                 "liquidated": r["worst_liq_distance_used"] >= 1.0})
    yearly = pd.DataFrame(rows)
    yearly.to_csv(out / "carry_yearly.csv", index=False)

    # 2. 2025-08 起各币各交易所的资金费率横截面
    rows = []
    for v, df in new.items():
        sums, cov = C.funding_panel(df, "USDC" if v == "hyperliquid" else "USDT")
        for coin in sums.columns:
            ok = cov[coin] >= 0.99
            x = sums[coin][ok]
            if len(x) < 200:
                continue
            rows.append({"venue": v, "coin": coin, "days": len(x), "funding_apr": x.mean() * 365,
                         "funding_apr_2026": x.loc["2026"].mean() * 365,
                         "negative_day_share": float((x < 0).mean()),
                         "worst_month_apr": float(x.resample("ME").mean().min() * 365)})
    cross = pd.DataFrame(rows)
    cross.to_csv(out / "carry_cross_section.csv", index=False)

    # 3. 轮动 vs 只做 BTC（名义 1 倍，含手续费 + 滑点）
    rows = []
    for v in C.NEW_VENUES:
        sums, cov = C.funding_panel(new[v], "USDC" if v == "hyperliquid" else "USDT")
        full = [c for c in sums.columns if (cov[c] >= 0.99).sum() >= 200]
        variants = [("BTC only", ["BTC"], 1, 1, 0.0002), ("ETH only", ["ETH"], 1, 1, 0.0002),
                    ("equal weight", full, len(full), 1, 0.0005)]
        variants += [(f"top3 every {w}w", full, 3, w, 0.0005) for w in (1, 4, 13)]
        for name, uni, k, w, slip in variants:
            r = C.rotation_carry(sums, cov, top_k=k, universe=uni, venue=v, nf=1.0,
                                 slippage=slip, every_weeks=w)
            rr = r["ret"].dropna()
            rows.append({"venue": v, "strategy": name, "days": len(rr),
                         "net_apr_notional_1x": rr.mean() * 365,
                         "worst_week": rr.rolling(7).sum().min()})
    rotation = pd.DataFrame(rows)
    rotation.to_csv(out / "carry_rotation.csv", index=False)

    # 4. 基差（Binance 标记价格 vs Coin Metrics 现货，00:00 UTC）与空单安全杠杆
    rows = []
    b = new["binance"]
    for coin in ("BTC", "ETH"):
        mark = b[(b["symbol"] == coin + "USDT") & (b["ts"].dt.hour == 0)].set_index("ts")["mark_price"]
        spot = price[coin].copy()
        spot.index = spot.index + pd.Timedelta(days=1)  # Coin Metrics 的 D 日价格是 D+1 日 00:00 UTC
        j = pd.concat([mark, spot], axis=1, join="inner").dropna()
        basis = j.iloc[:, 0] / j.iloc[:, 1] - 1
        rise = C.max_daily_rise(price[coin].loc["2020":])
        rows.append({"coin": coin, "basis_mean": basis.mean(), "basis_std": basis.std(),
                     "basis_p01": basis.quantile(0.01), "basis_p99": basis.quantile(0.99),
                     "max_1d_rise_2020_2026": rise,
                     "safe_leverage_band10": C.safe_leverage(rise, args.band)})
    for coin, g in b[b["quote"] == "USDT"].groupby("coin"):
        if coin in ("BTC", "ETH"):
            continue
        p = g.set_index("ts")["mark_price"].resample("D").last().dropna()
        rise = C.max_daily_rise(p)
        rows.append({"coin": coin, "max_1d_rise_2020_2026": np.nan, "max_1d_rise_since_2025_08": rise,
                     "safe_leverage_band10": C.safe_leverage(rise, args.band)})
    risk = pd.DataFrame(rows)
    risk.to_csv(out / "carry_risk.csv", index=False)

    # 2025-08 起连续持有（只建仓、平仓各一次）的 BTC 权益曲线
    for venue, mode in (("binance", "unified"), ("bybit", "unified"), ("hyperliquid", "separate")):
        nd = C.new_daily(new[venue], "BTC" + ("USDT" if venue != "hyperliquid" else ""))
        r = C.simulate_carry(nd, price["BTC"], venue=venue, mode=mode, leverage=1.0, band=args.band)
        curves[f"BTC {venue} {mode}" + (" L1" if mode == "separate" else "")] = r["equity"]
    eq = curves
    first = min(s.index[0] for s in eq.values())
    tb = pd.Series([C.tbill_rate(d) / 365 for d in pd.date_range(first, max(s.index[-1] for s in eq.values()))],
                   index=pd.date_range(first, max(s.index[-1] for s in eq.values())))
    eq["T-bill"] = (1 + tb).cumprod()
    plot_equity({k: v / v.iloc[0] for k, v in eq.items()}, out / "carry_btc_recent.png",
                title="BTC cash-and-carry since 2025-08 (net of costs; gaps skipped)")

    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.precision", 4):
        pv = yearly[yearly["mode"].isin(["unified", "separate L1", "separate L3"])].pivot_table(
            index=["coin", "venue", "mode"], columns="period", values="net_apr")
        print((pv * 100).round(1).to_string())
        print(rotation.to_string(index=False))
        print(risk.to_string(index=False))
    print(f"输出目录: {out.resolve()}")


def _cmd_btc(args: argparse.Namespace) -> None:
    from . import btc_overlay as B

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    price = B.btc_price(args.data_dir)
    periods = {"2014-06~": ("2014-06-01", None), "2022~ (OOS)": ("2022-01-01", None),
               "2024~": ("2024-01-01", None)}

    def stats(v: pd.Series) -> dict:
        st = summarize(v)
        return {"cagr": st["annual_return"], "sharpe": st["sharpe"], "max_dd": st["max_drawdown"]}

    # A. 现货 vs 合成多头：相对现货的年化超额
    f = B.btc_funding_daily(args.data_dir)
    segs = {"2020": ("2020", "2020"), "2021": ("2021", "2021"), "2022": ("2022", "2022"),
            "2023": ("2023", "2023"), "2025H2": ("2025-08-21", "2025-12-31"), "2026": ("2026", "2026")}
    rows = []
    variants = [("always", 30, 0.0)] + [("switch", lb, h) for lb in (7, 30) for h in (0.0, 0.01, 0.02)]
    for rule, lb, h in variants:
        x = B.synthetic_excess(f, rule, lb, h)
        row = {"rule": rule, "lookback": lb if rule == "switch" else None, "hurdle": h if rule == "switch" else None}
        for k, (s, e) in segs.items():
            row[k] = float(x["excess"].loc[s:e].dropna().mean() * 365)
        rows.append(row)
    pd.DataFrame(rows).to_csv(out / "btc_synthetic_vs_spot.csv", index=False)

    # B. 备兑看涨（模型估算）
    rows, yearly = [], {}
    for otm in (0.05, 0.10, 0.20, 0.30):
        for ivr in (1.0, 1.15, 1.3):
            for name, (s, e) in periods.items():
                cc = B.covered_call(price, otm=otm, iv_ratio=ivr, start=s, end=e)
                bh = price.loc[s:e]
                rows.append({"otm": otm, "iv_ratio": ivr, "period": name, **stats(cc["value"]),
                             "bh_cagr": summarize(bh)["annual_return"], "btc_units_end": cc["btc"].iloc[-1]})
                if name == "2014-06~" and ivr == 1.15 and otm in (0.10, 0.20):
                    yearly[f"covered call {otm:.0%} OTM"] = cc["value"]
    pd.DataFrame(rows).to_csv(out / "btc_covered_call.csv", index=False)

    # C. 部分趋势仓位
    rows = []
    for name, (s, e) in periods.items():
        rows.append({"period": name, "strategy": "buy & hold", **stats(price.loc[s:e]), "avg_btc": 1.0, "trades": 0})
        for n in (200, 140):
            for core in (0.0, 0.5, 0.7):
                for band, weekly in ((0.0, False), (0.03, False), (0.03, True)):
                    v = B.trend_overlay(price, n, core, band, weekly, start=s, end=e)
                    w = B.trend_weight(price, n, core, band, weekly).loc[s:e]
                    label = f"SMA{n} core {core:.0%}" + (f" band {band:.0%}" if band else "") + (" weekly" if weekly else "")
                    rows.append({"period": name, "strategy": label, **stats(v),
                                 "avg_btc": float(w.mean()), "trades": B.trades(w)})
    trend = pd.DataFrame(rows)
    trend.to_csv(out / "btc_trend_overlay.csv", index=False)

    v = B.trend_overlay(price, 200, 0.5, 0.03, start="2014-06-01")
    yearly["SMA200 core 50% band 3%"] = v
    yearly["buy & hold"] = price.loc["2014-06-01":]
    yr = pd.DataFrame({k: s.resample("YE").last() for k, s in yearly.items()}).pct_change().iloc[1:]
    yr.index = yr.index.year
    yr.to_csv(out / "btc_yearly.csv")
    rally = ("2026-06-30", str(price.index[-1].date()))
    rally_ret = {k: float(s.loc[rally[1]] / s.loc[rally[0]] - 1) for k, s in yearly.items()}
    (out / "btc_rally_2026.json").write_text(json.dumps({"window": rally, "returns": rally_ret}, indent=2))

    # D. 核心仓位比例：0%（全部按均线择时）到 100%（买入持有）
    start = "2014-06-01"
    bh = price.loc[start:] / price.loc[start]
    rows, roll_rows = [], []
    for core in (0.0, 0.25, 0.5, 0.75, 1.0):
        v = bh if core == 1.0 else B.trend_overlay(price, 200, core, 0.03, start=start)
        w = (pd.Series(1.0, index=bh.index) if core == 1.0
             else B.trend_weight(price, 200, core, 0.03).loc[start:])
        row = {"core": core, "avg_btc": float(w.mean()), "trades": B.trades(w)}
        for name, s0 in (("2014~", start), ("2018~", "2018-01-01"), ("2022~", "2022-01-01"), ("2024~", "2024-01-01")):
            x = v.loc[s0:]
            st = summarize(x / x.iloc[0])
            row |= {f"{name}_cagr": st["annual_return"], f"{name}_max_dd": st["max_drawdown"]}
        row["rally_2026"] = float(v.loc[rally[1]] / v.loc[rally[0]] - 1)
        rows.append(row)
        if core < 1.0:
            for days in (365, 730, 1095):
                ex = B.rolling_excess(v, bh, days)
                roll_rows.append({"core": core, "window_years": days // 365, "windows": len(ex),
                                  "beat_bh_share": float((ex > 0).mean()), "median_excess": float(np.median(ex)),
                                  "worst_excess": float(ex.min()), "best_excess": float(ex.max())})
    pd.DataFrame(rows).to_csv(out / "btc_core_spectrum.csv", index=False)
    pd.DataFrame(roll_rows).to_csv(out / "btc_core_rolling.csv", index=False)

    s = "2022-01-01"
    curves = {"buy & hold": price.loc[s:] / price.loc[s],
              "SMA200 core 50% band 3%": B.trend_overlay(price, 200, 0.5, 0.03, start=s),
              "covered call 10% OTM (model)": B.covered_call(price, otm=0.10, start=s)["value"]}
    plot_equity(curves, out / "btc_overlays.png", title="BTC holder overlays since 2022 (out-of-sample period)",
                price=price.loc[s:])

    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.precision", 3):
        print(trend[trend["strategy"].isin(["buy & hold", "SMA200 core 50%", "SMA200 core 50% band 3%",
                                            "SMA140 core 50% band 3%", "SMA200 core 0%"])].to_string(index=False))
        print((yr * 100).round(1).T.to_string())
        print(json.dumps(rally_ret, indent=2))
    print(f"输出目录: {out.resolve()}")


def _cmd_loan(args: argparse.Namespace) -> None:
    from . import btc_loan as L
    from .btc_overlay import btc_price, trend_overlay

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    price = btc_price(args.data_dir)
    start = "2014-06-01"

    # 1. 借款后不管：强平概率
    rows = []
    for ltv in (0.1, 0.2, 0.3, 0.4, 0.5):
        for h in (365, 730, 1095):
            for r in (0.05, 0.105):
                rows.append({**L.liquidation_frequency(price, ltv, h, r, start=start, step=3),
                             "borrow_rate": r, "drop_to_liquidation": L.liquidation_drop(ltv)})
    pd.DataFrame(rows).to_csv(out / "loan_liquidation_risk.csv", index=False)

    # 2. 借钱买 BTC 后一直持有 vs 只在上涨趋势里借款（核心 50% + 200 日均线）
    rows, curves = [], {}
    for s0 in (start, "2018-01-01", "2022-01-01", "2024-01-01", "2026-01-01"):
        def add(name, eq, liq=()):
            st = summarize(eq / eq.iloc[0])
            rows.append({"start": s0, "strategy": name, "cagr": st["annual_return"],
                         "max_dd": st["max_drawdown"], "liquidations": len(liq),
                         "first_liquidation": str(liq[0].date()) if liq else ""})
        add("buy & hold", price.loc[s0:])
        add("core 50% + SMA200, no loan", trend_overlay(price, 200, 0.5, 0.03, start=s0))
        for bf in (0.2, 0.3, 0.5):
            eq, liq = L.leveraged_hold(price, bf, 0.05, start=s0)
            add(f"borrow {bf:.0%} of BTC value & hold @5%", eq, liq)
        for bf in (0.5, 1.0):
            for r in (0.05, 0.105):
                eq, liq = L.levered_trend(price, 0.5, bf, r, start=s0)
                add(f"uptrend-only borrow {bf:.0%} of core @{r:.1%}", eq, liq)
                if s0 == "2022-01-01" and r == 0.105:
                    curves[f"uptrend-only borrow {bf:.0%} of core @10.5%"] = eq
    pd.DataFrame(rows).to_csv(out / "loan_strategies.csv", index=False)

    rows = []
    for bf in (0.5, 1.0, 1.5):
        worst, when = L.worst_ltv_levered_trend(price, 0.5, bf, start=start)
        rows.append({"borrow_frac_of_core": bf, "start_ltv": bf * 0.5 / (1 + bf * 0.5), "worst_ltv": worst,
                     "worst_date": str(when.date()) if when is not None else "",
                     "further_drop_to_liquidation": 1 - worst / 0.8})
    pd.DataFrame(rows).to_csv(out / "loan_uptrend_margin.csv", index=False)

    s0 = "2022-01-01"
    curves["core 50% + SMA200, no loan"] = trend_overlay(price, 200, 0.5, 0.03, start=s0)
    curves["buy & hold"] = price.loc[s0:] / price.loc[s0]
    plot_equity(curves, out / "loan_overlay.png",
                title="Borrowing against the BTC core only in uptrends (since 2022)")
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.precision", 3):
        print(pd.read_csv(out / "loan_strategies.csv").to_string(index=False))
        print(pd.read_csv(out / "loan_uptrend_margin.csv").to_string(index=False))
    print(f"输出目录: {out.resolve()}")


def _cmd_today(args: argparse.Namespace) -> None:
    from .today import Plan, daily_report, format_report

    if args.csv:
        close = data.load_csv(args.csv)["close"]
    elif args.source == "coinmetrics":
        close = data.load_or_fetch_coinmetrics("btc", args.data_dir, refresh=True)["close"]
    else:  # 默认：Binance 现货日线，只保留已收盘的 K 线
        start = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=args.history_days)).strftime("%Y-%m-%d")
        try:
            close = data.fetch_binance_daily(args.symbol, start)["close"]
        except RuntimeError as err:
            raise SystemExit(f"{err}\n无法访问 Binance：可以改用 --csv 指定本地日线文件，"
                             "或按操作手册在 TradingView 上手动查看 200 日均线。")
    age = (pd.Timestamp.now(tz="UTC").tz_localize(None).normalize() - close.index[-1]).days
    if args.from_kraken:
        h = _kraken_holdings()
        args.btc, args.cash = h.btc, h.cash_usd
        print(f"（已从 Kraken 读取：BTC {h.btc:.8f}，美元及稳定币 {h.cash_usd:,.2f}）")
    plan = Plan(core=args.core, sma_days=args.sma, band=args.band, borrow_frac=args.borrow)
    rep = daily_report(close, plan, args.btc, args.cash, args.debt)
    print(format_report(rep))
    if age > 2:
        print(f"! 注意：最新数据停在 {close.index[-1].date()}，已经是 {age} 天前，请换数据源或检查网络")


def _load_close_for_ai(args: argparse.Namespace) -> pd.Series:
    if args.csv:
        return data.load_csv(args.csv)["close"]
    start = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=500)).strftime("%Y-%m-%d")
    try:
        return data.fetch_binance_daily("BTCUSDT", start)["close"]
    except RuntimeError as err:
        raise SystemExit(f"{err}\n无法访问 Binance：请用 --csv 指定本地日线文件。")


def _ai_market_inputs(args: argparse.Namespace):
    """日线、资金费率、持仓量和美债利率；衍生品和利率只是参考，拿不到就跳过。"""
    from . import ai_advisor as A

    close = _load_close_for_ai(args)
    funding = tbill = oi = None
    source = "hyperliquid"
    try:  # Hyperliquid 对美国服务器（如 GitHub Actions）开放；拿不到再试 Binance
        funding = A.fetch_hyperliquid_funding()
        oi = A.fetch_hyperliquid_open_interest()
    except Exception as err:  # noqa: BLE001 - 衍生品数据只是参考信息，拿不到就跳过
        print(f"（Hyperliquid 数据获取失败：{err}）")
        try:
            funding, source = A.fetch_binance_funding(), "binance"
        except Exception as err2:  # noqa: BLE001
            print(f"（资金费率获取失败，跳过：{err2}）")
    try:
        tbill = A.fetch_tbill()
    except Exception as err:  # noqa: BLE001
        print(f"（美债利率获取失败，跳过：{err}）")
    return close, funding, tbill, oi, source


def _cmd_ai(args: argparse.Namespace) -> None:
    from . import ai_advisor as A

    close, funding, tbill, oi, source = _ai_market_inputs(args)

    if args.from_kraken:
        h = _kraken_holdings()
        args.btc, args.cash = h.btc, h.cash_usd
        print(f"（已从 Kraken 读取：BTC {h.btc:.8f}，美元及稳定币 {h.cash_usd:,.2f}）")
    current_pct = args.current_pct
    if current_pct is None and args.btc is not None:
        current_pct = A.orders(100, float(close.iloc[-1]), args.btc, args.cash, args.debt)["current_pct"]

    if args.dry_run:
        history = A.read_journal(args.journal)
        prev = current_pct if current_pct is not None else (history[-1]["final_pct"] if history else None)
        print("=== system ===\n" + A.SYSTEM_PROMPT)
        snap = A.market_snapshot(close, funding, tbill, funding_source=source, open_interest=oi)
        print("=== user ===\n" + A.build_user_prompt(snap, history, prev))
        return

    import anthropic

    g = A.Guardrails(enabled=not args.no_guardrails, max_step=args.max_step, min_change=args.min_change,
                     leverage_needs_uptrend=not args.allow_leverage_anytime)
    hint = ("请先配置 Claude API 凭据：运行 `ant auth login`，或设置环境变量 ANTHROPIC_API_KEY。"
            "可以先用 --dry-run 查看提示词。")
    try:
        rec = A.decide(anthropic.Anthropic(), close, args.journal, funding, tbill, current_pct,
                       samples=args.samples, guardrails=g, model=args.model, effort=args.effort,
                       funding_source=source, open_interest=oi)
    except anthropic.AuthenticationError as err:
        raise SystemExit(f"Claude API 认证失败：{err}\n{hint}")
    except anthropic.APIConnectionError as err:
        raise SystemExit(f"连不上 Claude API：{err}")
    except TypeError as err:  # SDK 找不到任何凭据时抛出
        if "authentication" not in str(err).lower():
            raise
        raise SystemExit(hint)
    order = (A.orders(rec["final_pct"], float(close.iloc[-1]), args.btc, args.cash, args.debt)
             if args.btc is not None else None)
    print(A.format_decision(rec, order))
    print(f"已写入日志: {Path(args.journal).resolve()}")


def _cmd_ai_snapshot(args: argparse.Namespace) -> None:
    from . import ai_advisor as A

    close, funding, tbill, oi, source = _ai_market_inputs(args)
    snap = A.market_snapshot(close, funding, tbill, funding_source=source, open_interest=oi,
                             extra=A.structured_data())
    text = json.dumps(snap, ensure_ascii=False, indent=2)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text + "\n")
    print(text)


def _cmd_ai_prompt(args: argparse.Namespace) -> None:
    from . import ai_advisor as A

    snap = json.loads(Path(args.snapshot).read_text())
    history = A.read_journal(args.journal)
    if not args.swing:
        print(A.routine_prompt(snap, history, history[-1]["final_pct"] if history else None))
        return
    swing = A.read_journal(args.swing_journal)
    trigger = json.loads(Path(args.swing).read_text())
    print(A.routine_prompt(snap, A.swing_history(swing, history), A.swing_previous_pct(swing, history)))
    print("\n" + A.swing_note(trigger))


def _cmd_ai_record(args: argparse.Namespace) -> None:
    from pydantic import ValidationError

    from . import ai_advisor as A

    snap = json.loads(Path(args.snapshot).read_text())
    answer = json.loads(Path(args.answer).read_text())
    sources = json.loads(Path(args.sources).read_text()) if args.sources else None
    try:
        rec = A.record_from_answer(answer, snap, args.journal, sources=sources, force=args.force)
    except (ValueError, ValidationError) as err:
        raise SystemExit(f"没有写入日志：{err}")
    text = A.format_decision(rec)
    print(text)
    if args.latest:
        Path(args.latest).write_text(text + "\n")
    print(f"已写入日志: {Path(args.journal).resolve()}")


def _cmd_ai_swing_record(args: argparse.Namespace) -> None:
    from pydantic import ValidationError

    from . import ai_advisor as A

    snap = json.loads(Path(args.snapshot).read_text())
    answer = json.loads(Path(args.answer).read_text())
    trigger = json.loads(Path(args.trigger).read_text())
    sources = json.loads(Path(args.sources).read_text()) if args.sources else None
    try:
        rec = A.record_swing(answer, snap, args.journal, A.read_journal(args.weekly_journal), trigger,
                             sources=sources)
    except (ValueError, ValidationError) as err:
        raise SystemExit(f"没有写入波段日志：{err}")
    text = f"【AI 波段】触发：{'、'.join(trigger.get('reasons', []))}，盘中价 {trigger['price']:,.0f}\n" + A.format_decision(rec)
    print(text)
    if args.latest:
        Path(args.latest).write_text(text + "\n")
    print(f"已写入波段日志: {Path(args.journal).resolve()}")


def _cmd_ai_review(args: argparse.Namespace) -> None:
    from . import ai_advisor as A

    journal = A.read_journal(args.journal)
    close = _load_close_for_ai(args)
    curves = A.review(journal, close, borrow_rate=args.borrow_rate)
    rows = {}
    for name in ("ai", "buy_hold", "core50_sma200"):
        st = summarize(curves[name])
        rows[name] = {"total_return": curves[name].iloc[-1] - 1, "max_drawdown": st["max_drawdown"],
                      "sharpe": st["sharpe"]}
    table = pd.DataFrame(rows).T
    print(f"区间: {curves.index[0].date()} ~ {curves.index[-1].date()}（{len(curves)} 天，{len(journal)} 次决定）")
    print(f"平均 AI 仓位: {curves['ai_position'].mean():.0%}")
    with pd.option_context("display.precision", 3):
        print(table.to_string())
    if len(curves) < 180:
        print("! 样本不到半年，结果主要是噪音，不要据此下结论。")
    swing = A.read_journal(args.swing_journal) if args.swing_journal else []
    print("\n" + A.calibration_summary(A.calibration(journal + swing, close)))
    if swing:
        sc = A.review_swing(swing, close, borrow_rate=args.borrow_rate)
        base = sc.index[0] - pd.Timedelta(days=1)
        window = {"ai_swing": sc}
        for name in ("ai", "buy_hold", "core50_sma200"):
            c = curves[name].loc[base:]
            window[name] = c / c.iloc[0]
        print(f"\nAI 波段模拟盘（自 {sc.index[0].date()} 起，{len(swing)} 次波段决定）")
        print("  " + "   ".join(f"{k} {v.iloc[-1] - 1:+.1%}" for k, v in window.items()))
    if args.plot:
        plot_equity({k: curves[k] for k in ("ai", "buy_hold", "core50_sma200")}, args.plot,
                    title="AI position advisor - paper trading", price=close.loc[curves.index[0]:])
        print(f"图: {Path(args.plot).resolve()}")


def _kraken_holdings():
    from . import kraken

    try:
        return kraken.holdings()
    except (kraken.KrakenError, OSError) as err:
        raise SystemExit(f"读取 Kraken 账户失败：{err}")


def _cmd_kraken(args: argparse.Namespace) -> None:
    from . import kraken

    h = _kraken_holdings()
    print(kraken.format_holdings(h, args.debt))
    if h.other:
        print("（其他资产不计入 BTC 仓位和现金；如有需要请换成 USD 或稳定币）")


def _cmd_brief(args: argparse.Namespace) -> None:
    from . import brief, kraken
    from .today import Plan

    if args.csv:
        close = data.load_csv(args.csv)["close"]
    else:
        try:
            close = kraken.daily_closes()
        except (kraken.KrakenError, OSError) as err:
            raise SystemExit(f"获取 Kraken 日线失败：{err}")
    h = _kraken_holdings()
    plan = Plan(core=args.core, sma_days=args.sma, band=args.band, borrow_frac=args.borrow)
    sig = brief.run(close, h.btc, h.cash_usd, args.debt, plan, state_dir=args.state_dir,
                    push=not args.no_push, always_push=args.always_push)
    print(sig["message"]["title"])
    print(sig["message"]["body"])
    if h.other:
        print("（未计入的其他资产：" + ", ".join(f"{k} {v:g}" for k, v in sorted(h.other.items())) + "）")
    status = "已推送" if sig["pushed"] else ("不需要推送" if not sig["reasons"] else "未推送（--no-push 或 Bark 未配置 / 推送失败）")
    print(f"推送: {status}；信号文件: {Path(args.state_dir).resolve() / 'latest_signal.json'}")


def _cmd_signal(args: argparse.Namespace) -> None:
    import json

    from . import brief, kraken, publish

    if args.csv:
        close = data.load_csv(args.csv)["close"]
    else:
        try:
            close = kraken.daily_closes()
        except (kraken.KrakenError, OSError) as err:
            raise SystemExit(f"获取 Kraken 日线失败：{err}")
    if args.no_ai:
        ai = None
    elif not args.ai_journal or args.ai_journal.startswith("http"):
        ai = brief.fetch_ai_decision(args.ai_journal or brief.AI_JOURNAL_URL)
    else:
        ai = _last_journal_entry(args.ai_journal)
    try:
        sig = publish.build(close, ai, max_close_age_days=args.max_close_age)
    except publish.StaleData as err:
        raise SystemExit(f"不发布：{err}")
    text = json.dumps(sig, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n")
    if args.history:
        hist = Path(args.history)
        hist.parent.mkdir(parents=True, exist_ok=True)
        with hist.open("a") as f:
            f.write(json.dumps(sig, ensure_ascii=False) + "\n")


def _cmd_intraday(args: argparse.Namespace) -> None:
    from . import hourly, intraday

    if args.csv:
        df = pd.read_csv(args.csv, index_col=0, parse_dates=True)
    else:
        df = hourly.fetch(args.start)
        Path(args.data_dir).mkdir(parents=True, exist_ok=True)
        df.to_csv(Path(args.data_dir) / "btc_usd_1h.csv.gz")
    close = df["close"].asfreq("h").ffill()
    print("买入持有:", {k: {m: round(v, 3) for m, v in d.items()} for k, d in intraday.buy_hold(close).items()})
    tables = []
    for cost in intraday.COSTS:
        t = intraday.evaluate(close, intraday.grid(), cost).assign(cost=cost)
        best = t.sort_values("is_sharpe", ascending=False).iloc[0]
        print(f"单边成本 {cost:.2%}：样本内最优 {best['strategy']}，样本外年化 {best['oos_annual_return']:.1%}，"
              f"夏普 {best['oos_sharpe']:.2f}；样本外跑赢买入持有的组合占比 "
              f"{(t['oos_annual_return'] > intraday.buy_hold(close)['oos']['annual_return']).mean():.0%}")
        tables.append(t)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.concat(tables).to_csv(out / "intraday_grid.csv", index=False, float_format="%.4f")
    print(f"完整结果: {out / 'intraday_grid.csv'}")


def _last_journal_entry(path: str) -> dict | None:
    import json

    p = Path(path)
    if not p.exists():
        return None
    lines = [line for line in p.read_text().splitlines() if line.strip()]
    return json.loads(lines[-1]) if lines else None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="money_seeker", description="虚拟币日线网格策略回测")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--symbol", default="BTCUSDT", help="Binance 交易对，默认 BTCUSDT")
        sp.add_argument("--start", default="2023-01-01", help="开始日期 YYYY-MM-DD")
        sp.add_argument("--end", default=None, help="结束日期 YYYY-MM-DD，默认至昨天")
        sp.add_argument("--data-dir", default="data", help="数据缓存目录")

    f = sub.add_parser("fetch", help="拉取日线数据并保存为 CSV")
    common(f)
    f.set_defaults(func=_cmd_fetch)

    b = sub.add_parser("backtest", help="运行网格策略回测")
    common(b)
    src = b.add_mutually_exclusive_group()
    src.add_argument("--csv", help="使用本地 CSV（列: date,open,high,low,close[,volume]）")
    src.add_argument("--demo", action="store_true", help="使用离线模拟数据，无需联网")
    b.add_argument("--refresh", action="store_true", help="忽略缓存，重新拉取")
    b.add_argument("--lower", type=float, help="网格下沿价格")
    b.add_argument("--upper", type=float, help="网格上沿价格")
    b.add_argument("--range-pct", type=float, default=0.3,
                   help="未给出上下沿时，按首日开盘价 ±该比例 设定，默认 0.3")
    b.add_argument("--grids", type=int, default=20, help="网格数量，默认 20")
    b.add_argument("--geometric", action="store_true", help="使用等比网格（默认等差）")
    b.add_argument("--capital", type=float, default=10_000, help="初始资金（计价币），默认 10000")
    b.add_argument("--fee", type=float, default=0.001, help="单边手续费率，默认 0.001")
    b.add_argument("--risk-free", type=float, default=0.0, help="年化无风险利率，默认 0")
    b.add_argument("--out-dir", default="output", help="结果输出目录")
    b.add_argument("--stop-low", type=float, help="收盘价跌破它就全部卖出并停止")
    b.add_argument("--stop-high", type=float, help="收盘价涨破它就全部卖出并停止")
    b.set_defaults(func=_cmd_backtest)

    gp = sub.add_parser("grid-plan", help="区间网格的实盘挂单计划（每格买卖价、数量、止损）")
    gp.add_argument("--lower", type=float, required=True)
    gp.add_argument("--upper", type=float, required=True)
    gp.add_argument("--grids", type=int, default=10)
    gp.add_argument("--capital", type=float, required=True, help="投入网格的资金（USD）")
    gp.add_argument("--price", type=float, required=True, help="当前价格")
    gp.add_argument("--fee", type=float, default=0.0025, help="单边手续费率，默认 Kraken 挂单 0.0025")
    gp.add_argument("--stop-low", type=float, help="收盘价跌破它就全部卖出并停止")
    gp.add_argument("--stop-high", type=float, help="收盘价涨破它就全部卖出并停止")
    gp.set_defaults(func=_cmd_grid_plan)

    r = sub.add_parser("research", help="多策略样本内选参 + 样本外检验（Coin Metrics 收盘价数据）")
    r.add_argument("--assets", nargs="+", default=["btc", "eth"],
                   help="币种，第一个用于选参数，其余用于交叉验证；默认 btc eth")
    r.add_argument("--is-start", default="2016-01-01", help="样本内开始")
    r.add_argument("--is-end", default="2021-12-31", help="样本内结束")
    r.add_argument("--oos-start", default="2022-01-01", help="样本外开始")
    r.add_argument("--oos-end", default=None, help="样本外结束，默认到最新")
    r.add_argument("--data-dir", default="data", help="数据缓存目录")
    r.add_argument("--refresh", action="store_true", help="忽略缓存重新拉数据")
    r.add_argument("--out-dir", default="output/research", help="结果输出目录")
    r.set_defaults(func=_cmd_research)

    u = sub.add_parser("universe", help="多币种验证周线时间序列动量（含安慰剂检验、等权组合）")
    u.add_argument("--assets", nargs="+", default=None,
                   help="币种列表，默认 BTC、ETH 加上 universe.EXTRA_ASSETS 中的 23 个币")
    u.add_argument("--lookback", type=int, default=4, help="主检验的回看周数，默认 4")
    u.add_argument("--oos-start", default="2022-01-01", help="样本外开始日期")
    u.add_argument("--long-start", default="2018-08-01", help="长区间组合的开始日期")
    u.add_argument("--data-dir", default="data", help="数据缓存目录")
    u.add_argument("--refresh", action="store_true", help="忽略缓存重新拉数据")
    u.add_argument("--out-dir", default="output/universe", help="结果输出目录")
    u.set_defaults(func=_cmd_universe)

    ro = sub.add_parser("rotation", help="横截面动量轮动：样本内选参、样本外检验、随机选币安慰剂")
    ro.add_argument("--universe", choices=("25", "42"), default="42",
                    help="25 = BTC、ETH 加 23 个币；42 = 再加 17 个币（含崩盘币），默认 42")
    ro.add_argument("--exclude", nargs="*", default=[], help="排除的币，例如 --exclude zec")
    ro.add_argument("--is-start", default="2018-08-01", help="样本内开始")
    ro.add_argument("--is-end", default="2021-12-31", help="样本内结束")
    ro.add_argument("--oos-start", default="2022-01-01", help="样本外开始")
    ro.add_argument("--placebo", type=int, default=300, help="随机选币次数，默认 300")
    ro.add_argument("--data-dir", default="data", help="数据缓存目录")
    ro.add_argument("--refresh", action="store_true", help="忽略缓存重新拉数据")
    ro.add_argument("--out-dir", default="output/rotation", help="结果输出目录")
    ro.set_defaults(func=_cmd_rotation)

    fu = sub.add_parser("funding", help="资金费率策略：期现套利 + 资金费率择时")
    fu.add_argument("--coin", default="BTC", choices=("BTC", "ETH"), help="用于选参数的币，默认 BTC")
    fu.add_argument("--is-start", default="2020-01-15", help="样本内开始")
    fu.add_argument("--is-end", default="2021-12-31", help="样本内结束")
    fu.add_argument("--oos-start", default="2022-01-01", help="样本外开始")
    fu.add_argument("--oos-end", default="2023-12-31", help="样本外结束（资金费率数据到 2023 年底）")
    fu.add_argument("--data-dir", default="data", help="数据缓存目录")
    fu.add_argument("--refresh", action="store_true", help="忽略缓存重新拉数据")
    fu.add_argument("--out-dir", default="output/funding", help="结果输出目录")
    fu.set_defaults(func=_cmd_funding)

    oc = sub.add_parser("onchain", help="链上数据择时：MVRV、Puell、算力、交易所余额、活跃地址")
    oc.add_argument("--is-start", default="2012-01-01", help="样本内开始（BTC）")
    oc.add_argument("--is-end", default="2021-12-31", help="样本内结束")
    oc.add_argument("--oos-start", default="2022-01-01", help="样本外开始")
    oc.add_argument("--data-dir", default="data", help="数据缓存目录")
    oc.add_argument("--refresh", action="store_true", help="忽略缓存重新拉数据")
    oc.add_argument("--out-dir", default="output/onchain", help="结果输出目录")
    oc.set_defaults(func=_cmd_onchain)

    ca = sub.add_parser("carry", help="期现套利细化：2025–2026 新数据、账户模式、杠杆、基差、轮动")
    ca.add_argument("--band", type=float, default=0.10, help="分账户模式下价格偏离多少就调仓，默认 0.10")
    ca.add_argument("--data-dir", default="data", help="数据缓存目录")
    ca.add_argument("--refresh", action="store_true", help="忽略缓存重新拉数据")
    ca.add_argument("--out-dir", default="output/carry", help="结果输出目录")
    ca.set_defaults(func=_cmd_carry)

    bt = sub.add_parser("btc", help="BTC 持仓增强：现货 vs 合成多头、备兑看涨、部分趋势仓位")
    bt.add_argument("--data-dir", default="data", help="数据缓存目录")
    bt.add_argument("--out-dir", default="output/btc", help="结果输出目录")
    bt.set_defaults(func=_cmd_btc)

    lo = sub.add_parser("loan", help="抵押 BTC 借款：强平概率、借钱加仓、只在上涨趋势里借款")
    lo.add_argument("--data-dir", default="data", help="数据缓存目录")
    lo.add_argument("--out-dir", default="output/loan", help="结果输出目录")
    lo.set_defaults(func=_cmd_loan)

    td = sub.add_parser("today", help="每日执行助手：今天的模式、是否需要调仓、具体下单数量")
    td.add_argument("--source", choices=("binance", "coinmetrics"), default="binance",
                    help="价格来源，默认 Binance 现货日线（需要能访问 Binance）")
    td.add_argument("--csv", help="改用本地 CSV（列 date,close 等）")
    td.add_argument("--symbol", default="BTCUSDT", help="Binance 交易对")
    td.add_argument("--history-days", type=int, default=500, help="拉取多少天历史，需大于均线天数")
    td.add_argument("--btc", type=float, help="当前持有的 BTC 总数（含核心与抵押部分）")
    td.add_argument("--cash", type=float, default=0.0, help="当前现金 / 美债 / 货币基金（USD）")
    td.add_argument("--debt", type=float, default=0.0, help="当前借款余额（USD，含应计利息）")
    td.add_argument("--core", type=float, default=0.5, help="永远持有的比例，默认 0.5")
    td.add_argument("--sma", type=int, default=200, help="均线天数，默认 200")
    td.add_argument("--band", type=float, default=0.03, help="缓冲区，默认 0.03")
    td.add_argument("--borrow", type=float, default=0.0,
                    help="上涨模式借款 = 核心价值 × 该比例；方案 B 用 0（默认），方案 C 用 0.5")
    td.add_argument("--data-dir", default="data", help="数据缓存目录")
    td.add_argument("--from-kraken", action="store_true",
                    help="从 Kraken 读取 BTC 和美元/稳定币余额（需要环境变量 KRAKEN_API_KEY / KRAKEN_API_SECRET）")
    td.set_defaults(func=_cmd_today)

    ai = sub.add_parser("ai", help="AI 仓位顾问：Claude 综合行情、新闻、宏观，给出 0%–150% 的 BTC 仓位")
    ai.add_argument("--csv", help="改用本地日线 CSV（默认 Binance）")
    ai.add_argument("--journal", default="ai_journal/decisions.jsonl", help="决策日志路径")
    ai.add_argument("--btc", type=float, help="当前 BTC 总数（给出后会算出具体下单数量）")
    ai.add_argument("--cash", type=float, default=0.0, help="当前现金 / 美债（USD）")
    ai.add_argument("--debt", type=float, default=0.0, help="当前借款（USD）")
    ai.add_argument("--current-pct", type=float, help="当前仓位百分比（不给则按 --btc 计算或用上次决定）")
    ai.add_argument("--samples", type=int, default=1, help="调用几次取中位数，默认 1（每次都会计费）")
    ai.add_argument("--model", default="claude-opus-5-5", help="Claude 模型")
    ai.add_argument("--effort", default="high", choices=("low", "medium", "high", "xhigh", "max"))
    ai.add_argument("--max-step", type=int, default=25, help="护栏：单次最多调整的百分点")
    ai.add_argument("--min-change", type=int, default=10, help="护栏：小于该变化则不调")
    ai.add_argument("--allow-leverage-anytime", action="store_true", help="护栏：允许在下跌模式下加杠杆")
    ai.add_argument("--no-guardrails", action="store_true", help="关闭全部护栏，完全按模型输出")
    ai.add_argument("--dry-run", action="store_true", help="只打印发给模型的提示词，不调用 API")
    ai.add_argument("--from-kraken", action="store_true",
                    help="从 Kraken 读取当前持仓（只在本地使用，不要在公开的 GitHub Actions 里用）")
    ai.set_defaults(func=_cmd_ai)

    ar = sub.add_parser("ai-review", help="按 AI 决策日志做模拟盘，与买入持有和 200 日均线方案对比")
    ar.add_argument("--csv", help="改用本地日线 CSV（默认 Binance）")
    ar.add_argument("--journal", default="ai_journal/decisions.jsonl", help="决策日志路径")
    ar.add_argument("--borrow-rate", type=float, default=0.08, help="仓位超过 100% 时的借款年利率")
    ar.add_argument("--plot", help="保存净值对比图的路径")
    ar.add_argument("--swing-journal", help="AI 波段模拟盘日志，给出时一并评估")
    ar.set_defaults(func=_cmd_ai_review)

    sn = sub.add_parser("ai-snapshot", help="只生成 AI 顾问用的行情快照（JSON），不调用 Claude")
    sn.add_argument("--csv", help="改用本地日线 CSV（默认 Binance）")
    sn.add_argument("--out", default="ai_journal/snapshot.json")
    sn.set_defaults(func=_cmd_ai_snapshot)

    ap = sub.add_parser("ai-prompt", help="打印给 Claude Code 定时任务的完整说明（规则、本次输入、输出结构）")
    ap.add_argument("--snapshot", default="ai_journal/snapshot.json")
    ap.add_argument("--journal", default="ai_journal/decisions.jsonl")
    ap.add_argument("--swing", help="波段模式：触发检查输出的 JSON 文件（scripts/swing_check.py）")
    ap.add_argument("--swing-journal", default="ai_journal/swing_decisions.jsonl")
    ap.set_defaults(func=_cmd_ai_prompt)

    sw = sub.add_parser("ai-swing-record", help="校验并记录一次 AI 波段决定（独立日志，护栏相同）")
    sw.add_argument("--answer", required=True)
    sw.add_argument("--trigger", required=True, help="触发检查输出的 JSON 文件")
    sw.add_argument("--snapshot", default="ai_journal/snapshot.json")
    sw.add_argument("--journal", default="ai_journal/swing_decisions.jsonl")
    sw.add_argument("--weekly-journal", default="ai_journal/decisions.jsonl")
    sw.add_argument("--latest", help="同时把结果写到这个文件（例如 ai_journal/swing_latest.md）")
    sw.add_argument("--sources")
    sw.set_defaults(func=_cmd_ai_swing_record)

    rc = sub.add_parser("ai-record", help="校验定时任务给出的决定 JSON，套用护栏后写入日志")
    rc.add_argument("--answer", required=True, help="模型输出的决定 JSON 文件")
    rc.add_argument("--snapshot", default="ai_journal/snapshot.json")
    rc.add_argument("--journal", default="ai_journal/decisions.jsonl")
    rc.add_argument("--latest", help="同时把格式化结果写到这个文件（例如 ai_journal/latest.md）")
    rc.add_argument("--sources", help="参考来源 JSON 文件：[{\"title\": ..., \"url\": ...}]")
    rc.add_argument("--force", action="store_true", help="同一收盘日已有记录时仍然写入")
    rc.set_defaults(func=_cmd_ai_record)

    kr = sub.add_parser("kraken", help="Kraken 只读同步：显示 BTC、美元及稳定币余额和当前 BTC 仓位")
    kr.add_argument("--debt", type=float, default=0.0, help="Kraken 之外的借款（USD），用于计算仓位")
    kr.set_defaults(func=_cmd_kraken)

    br = sub.add_parser("brief", help="本地每日简报：Kraken 持仓 + 方案 B + AI 最新决定，通过 Bark 推送")
    br.add_argument("--debt", type=float, default=0.0, help="Kraken 之外的借款余额（USD）")
    br.add_argument("--borrow", type=float, default=0.0, help="方案 C 的借款比例（核心价值 × 该值），方案 B 用 0")
    br.add_argument("--core", type=float, default=0.5, help="永远持有的比例，默认 0.5")
    br.add_argument("--sma", type=int, default=200, help="均线天数，默认 200")
    br.add_argument("--band", type=float, default=0.03, help="缓冲区，默认 0.03")
    br.add_argument("--csv", help="改用本地日线 CSV（默认 Kraken 公开日线）")
    br.add_argument("--state-dir", default="state", help="信号文件和推送状态的目录")
    br.add_argument("--no-push", action="store_true", help="只计算和打印，不推送")
    br.add_argument("--always-push", action="store_true", help="即使没有新情况也推送一次（测试用）")
    br.set_defaults(func=_cmd_brief)

    sg = sub.add_parser("signal", help="公开信号文件（不含持仓）：方案 B / C 目标仓位 + AI 最新决定，供本地下单程序读取")
    sg.add_argument("--out", help="写入 JSON 文件，例如 signal/latest.json")
    sg.add_argument("--history", help="同时追加一行到历史文件，例如 signal/history.jsonl")
    sg.add_argument("--ai-journal", help="AI 决策日志：本地 decisions.jsonl 路径或 URL，默认 GitHub 上公开的 ai-journal")
    sg.add_argument("--no-ai", action="store_true", help="不带 AI 决定")
    sg.add_argument("--csv", help="改用本地日线 CSV（默认 Kraken 公开日线）")
    sg.add_argument("--max-close-age", type=int, default=1, help="最新收盘距今超过多少天就拒绝发布，默认 1")
    sg.set_defaults(func=_cmd_signal)

    it = sub.add_parser("intraday", help="小时线动量（日内 / 超短线）：样本内选参、样本外检验、手续费敏感性")
    it.add_argument("--csv", help="已下载的小时线 CSV（默认从 Coinbase 下载）")
    it.add_argument("--start", default="2016-01-01")
    it.add_argument("--data-dir", default="data")
    it.add_argument("--out-dir", default="reports")
    it.set_defaults(func=_cmd_intraday)
    return p


def main(argv: list[str] | None = None) -> None:
    try:  # 读取本项目目录下的 .env（密钥、Bark 配置），和 pm-maker 的习惯一致
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
