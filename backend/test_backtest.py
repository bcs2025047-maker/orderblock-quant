from app.backtest.simulator import BacktestConfig, run_walk_forward_backtest


def print_report(title: str, res: dict) -> None:
    meta = res["meta"]
    is_m = res["in_sample"]
    oos_m = res["out_of_sample"]
    mc = res["monte_carlo"]

    print(f"\n==================== {title} ====================")
    print(
        f"Symbols: {meta['symbols_tested']} | 5m Bars Scanned: {meta['bars_scanned']:,} | "
        f"Runtime: {meta['runtime_ms']} ms"
    )
    print(
        f"IN-SAMPLE  (70%): Trades={is_m['trades']:>4} | WR={is_m['win_rate_pct']:>5.1f}% | "
        f"PF={is_m['profit_factor']:>4.2f} | Exp={is_m['expectancy_r']:+.3f}R | "
        f"Ret={is_m['total_return_pct']:+.2f}% | MaxDD={is_m['max_drawdown_pct']:.2f}% | Sharpe={is_m['sharpe_ratio']:.2f}"
    )
    print(
        f"OUT-SAMPLE (30%): Trades={oos_m['trades']:>4} | WR={oos_m['win_rate_pct']:>5.1f}% | "
        f"PF={oos_m['profit_factor']:>4.2f} | Exp={oos_m['expectancy_r']:+.3f}R | "
        f"Ret={oos_m['total_return_pct']:+.2f}% | MaxDD={oos_m['max_drawdown_pct']:.2f}% | Sharpe={oos_m['sharpe_ratio']:.2f}"
    )
    print(
        f"MONTE CARLO ({mc['runs']} runs on {mc['scope']}, n={mc['sample_trades']}): "
        f"p05={mc['p05_return_pct']:+.2f}% | p50={mc['p50_return_pct']:+.2f}% | p95={mc['p95_return_pct']:+.2f}% | "
        f"p95 MaxDD={mc['p95_max_dd_pct']:.2f}% | P(Profit)={mc['prob_profitable_pct']:.1f}%"
    )


def main() -> None:
    # Run 1 warms up Numba JIT compilation; Run 2 shows true compiled throughput
    cfg_filtered = BacktestConfig(
        require_mtf=True,
        require_vwap=True,
        min_impulse_rvol=1.5,
        use_chop_filter=True,
        risk_reward=2.0,
        sl_atr_buffer=0.75,
        slippage_bps=2.5,
    )
    res_filtered = run_walk_forward_backtest(cfg_filtered)
    print_report("STRATEGY A: Confirmed OB + MTF + VWAP + RVOL + CHOP", res_filtered)

    cfg_raw = BacktestConfig(
        require_mtf=False,
        require_vwap=False,
        min_impulse_rvol=0.0,
        use_chop_filter=False,
        risk_reward=2.0,
        sl_atr_buffer=0.75,
        slippage_bps=2.5,
    )
    res_raw = run_walk_forward_backtest(cfg_raw)
    print_report("STRATEGY B: Confirmed 5m OB Only (No MTF/VWAP/CHOP)", res_raw)

    attr = res_raw["attribution"]
    print(
        f"\n[MTF Attribution on Baseline] MTF Trades: {attr['mtf_only']['trades']} "
        f"(WR {attr['mtf_only']['win_rate_pct']}%, Exp {attr['mtf_only']['expectancy_r']:+.3f}R) | "
        f"Non-MTF Trades: {attr['non_mtf']['trades']} "
        f"(WR {attr['non_mtf']['win_rate_pct']}%, Exp {attr['non_mtf']['expectancy_r']:+.3f}R)"
    )


if __name__ == "__main__":
    main()