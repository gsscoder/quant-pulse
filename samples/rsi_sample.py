"""Minimal usage sample: compute an RSI signal via quant_pulse."""

import yaml

from quant_pulse import Context

with open('config/dev.yaml') as f:
    cfg = yaml.safe_load(f)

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
