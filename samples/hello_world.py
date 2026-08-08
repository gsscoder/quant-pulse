"""Simplest possible quant_pulse usage: no YAML, no network, no services."""

import logging

from quant_pulse import Context, ConfigBuilder

logging.disable(logging.CRITICAL)  # only 1 signal configured; silence the noisy dependency-reject logs

cfg = ConfigBuilder().signal('happy_hello', 'hello_signal', mood='happy').build()

with Context.from_dict(cfg) as ctx:
    sig = ctx.get_signal_handler('happy_hello')
    out = sig.compute_signal(target='test', signal_op='greet', request={'subject': 'World'})
    print(out.result if not out.errors else out.errors)
