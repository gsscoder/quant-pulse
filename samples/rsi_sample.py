"""Minimal usage sample: compute an RSI signal via quant_pulse."""

from quant_pulse import Context, ConfigBuilder

cfg = (
    ConfigBuilder()
    .hyperliquid_client('hl_client')
    .cache_manager()
    .ohlcv('hl_ohlcv', using=['hl_client', 'cache_manager'])
    .signal('rsi_hyperliquid', 'rsi_signal', ohlcv_service='hl_ohlcv')
    .build()
)

with Context.from_dict(cfg) as ctx:
    sig = ctx.get_signal_handler('rsi_hyperliquid')
    out = sig.compute_signal(
        target='BTC',
        signal_op='compute_rsi',
        request={'period': 14, 'timeframe': '1h'}
    )

    if out.errors:
        print('errors:')
        for err_id, err_message in out.errors.items():
            print(f"  - {err_id}: {err_message}")
    else:
        print(f"""target: {out.result['symbol']}
latest_rsi: {out.result['latest_rsi']}
regime: {out.result['regime']}
computed_at: {out.computed_at}""")
