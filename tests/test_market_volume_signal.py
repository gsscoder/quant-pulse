"""
Unit tests for quant_pulse.handlers.market_volume_signal.MarketVolumeSignal.

Source of truth: the MarketVolumeSignal contract as specified by the task that
generated this test file (handler authored in parallel, contract given
verbatim - not read from the handler source itself). Key contract points:
    - Handler config requires 'exchange_service' (str) resolved via
      self._ctx.get_service(name).
    - compute_signal(target, signal_op, request):
        * signal_op must be 'list_markets' (case-insensitive), else
          errors['INVALID_OPERATION'].
        * target: non-empty string. '*' -> list_markets(quote=None).
          Any other non-empty string -> list_markets(quote=target).
          Blank/empty target -> errors['INVALID_TARGET'].
        * request optional; request.get('top', 100), default 100 when
          request is falsy/None. top=-1 means uncapped. top<=0 and
          top!=-1, or non-integer top -> errors['INVALID_REQUEST'].
        * Success: result = {'exchange', 'quote', 'count', 'markets'},
          errors == {}. Truncation: markets = full_list[:top] unless
          top == -1.
        * Missing service / service lacking list_markets -> errors
          ['HANDLER_ERROR'], result=None.
        * list_markets() raising -> caught, errors['HANDLER_ERROR'],
          result=None; compute_signal never raises.
        * Empty markets list from the service is not an error (count=0,
          markets=[], errors == {}).

Test pattern follows tests/test_signal_composition.py's
_make_context_with_handlers approach: build a bare Context({}, {}), inject
a fake service directly into ctx._service_registry, and inject the
MarketVolumeSignal class directly into ctx._handler_registry._handler_classes,
bypassing real service/handler loading.

GAPS / ASSUMPTIONS
==================
- ASSUMPTION: Since MarketVolumeSignal is authored in parallel and may not exist
  yet at collection time, the top-level import is wrapped so this file can
  still be collected; if the import fails, all tests in this module are
  skipped with a clear reason (see `pytestmark` below) rather than
  producing misleading failures unrelated to test logic.
- GAP: The contract does not specify case-insensitivity behavior end to
  end through Context, since Context._SignalProxy.compute_signal() already
  lowercases signal_op before calling the handler. This makes the
  handler's own case-insensitive check largely unobservable through this
  call path; not separately tested here (would require calling the
  handler's _validate_impl/_compute_signal_impl directly, which is out of
  scope for the given Context-level test pattern).
"""

import logging
import uuid

import pytest

from quant_pulse import Context
from quant_pulse._core.service_abc import Service

try:
    from quant_pulse.handlers.market_volume_signal import MarketVolumeSignal
    _IMPORT_ERROR = None
except Exception as exc:  # noqa: BLE001 - deliberately broad: handler may not exist yet
    MarketVolumeSignal = None
    _IMPORT_ERROR = exc

pytestmark = pytest.mark.skipif(
    MarketVolumeSignal is None,
    reason=(
        "quant_pulse.handlers.market_volume_signal.MarketVolumeSignal not importable yet "
        f"(expected if the handler is still being authored in parallel): {_IMPORT_ERROR!r}"
    ),
)


class FakeExchangeService(Service):
    """
    Minimal fake exchange service for MarketVolumeSignal tests.

    Not a shared mock (deliberately not added to tests/mock_types.py) -
    this stub exists only to exercise MarketVolumeSignal's contract with the
    exchange service it depends on.
    """

    def __init__(self, markets: list, raise_error: bool = False):
        # Deliberately skip Service.__init__ (no config/logger plumbing needed for this stub).
        self._markets = markets
        self._raise_error = raise_error
        self.last_quote_arg = 'UNSET'

    def get_metadata(self):
        return {
            'unique_id': str(uuid.uuid4()),
            'name': 'fake_exchange',
            'version': '0.1.0',
            'author': 'test',
        }

    def list_markets(self, quote=None):
        self.last_quote_arg = quote
        if self._raise_error:
            raise RuntimeError("simulated exchange failure")
        return self._markets

    def get_exchange_name(self):
        return 'FakeExchange'


class FakeExchangeServiceNoListMarkets(Service):
    """Fake exchange service missing list_markets entirely (for the 'lacks method' case)."""

    def __init__(self):
        pass

    def get_metadata(self):
        return {
            'unique_id': str(uuid.uuid4()),
            'name': 'fake_exchange_incomplete',
            'version': '0.1.0',
            'author': 'test',
        }

    def get_exchange_name(self):
        return 'FakeExchangeIncomplete'


def _make_markets_ctx(logger, exchange_service_name: str, service_instance) -> Context:
    """
    Build a bare Context, inject a fake exchange service directly into the
    service registry, inject the MarketVolumeSignal class directly into the
    handler registry, and wire a single 'test_markets' signal profile.
    Mirrors _make_context_with_handlers() in tests/test_signal_composition.py.
    """
    ctx = Context({}, {}, logger=logger)
    if service_instance is not None:
        ctx._service_registry.register(exchange_service_name, service_instance)
    ctx._handler_registry._handler_classes['market_volume_signal'] = MarketVolumeSignal
    ctx._signals = {
        'test_markets': {
            '_binding': 'market_volume_signal',
            'exchange_service': exchange_service_name,
        },
    }
    return ctx


def _make_markets(count: int) -> list:
    return [f'MKT{i}' for i in range(count)]


# ---------------------------------------------------------------------------
# 1. Quote passthrough: explicit target
# ---------------------------------------------------------------------------

def test_target_is_passed_through_as_quote(test_logger):
    """Non-'*' target is forwarded verbatim to list_markets(quote=target)."""
    stub = FakeExchangeService(markets=['ZEUR', 'ZUSD-PAIR'])
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('ZUSD', 'list_markets', None)

        assert stub.last_quote_arg == 'ZUSD'
        assert outcome.errors == {}
        assert outcome.result['quote'] == 'ZUSD'
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 2. Quote passthrough: '*' means no filter
# ---------------------------------------------------------------------------

def test_wildcard_target_means_no_quote_filter(test_logger):
    """target='*' calls list_markets(quote=None), not quote='*'."""
    stub = FakeExchangeService(markets=['A', 'B'])
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', None)

        assert stub.last_quote_arg is None
        assert outcome.errors == {}
        assert outcome.result['quote'] is None
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 3. Default cap of 100 when request is absent
# ---------------------------------------------------------------------------

def test_default_top_caps_at_100_when_request_is_none(test_logger):
    """With no request dict, default top=100 truncates a larger market list."""
    stub = FakeExchangeService(markets=_make_markets(150))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', None)

        assert outcome.errors == {}
        assert outcome.result['count'] == 100
        assert len(outcome.result['markets']) == 100
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 4. top=-1 is uncapped
# ---------------------------------------------------------------------------

def test_top_minus_one_returns_uncapped_full_list(test_logger):
    """top=-1 disables truncation entirely, returning the full market list."""
    stub = FakeExchangeService(markets=_make_markets(150))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', {'top': -1})

        assert outcome.errors == {}
        assert outcome.result['count'] == 150
        assert len(outcome.result['markets']) == 150
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 5. top=25 truncates and preserves ordering
# ---------------------------------------------------------------------------

def test_top_25_truncates_preserving_order(test_logger):
    """top=25 returns exactly the first 25 entries from list_markets, in order."""
    markets = _make_markets(150)
    stub = FakeExchangeService(markets=markets)
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', {'top': 25})

        assert outcome.errors == {}
        assert outcome.result['count'] == 25
        assert outcome.result['markets'] == markets[:25]
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 6. Invalid top values (0 and negative, excluding the -1 sentinel)
# ---------------------------------------------------------------------------

def test_top_zero_is_invalid_request(test_logger):
    """top=0 is neither a positive cap nor the -1 sentinel -> INVALID_REQUEST."""
    stub = FakeExchangeService(markets=_make_markets(10))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', {'top': 0})

        assert 'INVALID_REQUEST' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()


def test_top_minus_two_is_invalid_request(test_logger):
    """Negative top other than the -1 sentinel -> INVALID_REQUEST."""
    stub = FakeExchangeService(markets=_make_markets(10))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', {'top': -2})

        assert 'INVALID_REQUEST' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()


def test_non_integer_top_is_invalid_request(test_logger):
    """A non-integer top value -> INVALID_REQUEST."""
    stub = FakeExchangeService(markets=_make_markets(10))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', {'top': 'lots'})

        assert 'INVALID_REQUEST' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 7. Wrong signal_op
# ---------------------------------------------------------------------------

def test_wrong_signal_op_is_invalid_operation(test_logger):
    """Any signal_op other than 'list_markets' -> INVALID_OPERATION."""
    stub = FakeExchangeService(markets=_make_markets(5))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'compute_markets', None)

        assert 'INVALID_OPERATION' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 8. Missing / incomplete exchange service
# ---------------------------------------------------------------------------

def test_unregistered_exchange_service_is_handler_error(test_logger):
    """exchange_service name in config that was never registered -> HANDLER_ERROR."""
    ctx = _make_markets_ctx(test_logger, 'never_registered', service_instance=None)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', None)

        assert 'HANDLER_ERROR' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()


def test_exchange_service_missing_list_markets_method_is_handler_error(test_logger):
    """Registered service that lacks a list_markets method -> HANDLER_ERROR."""
    stub = FakeExchangeServiceNoListMarkets()
    ctx = _make_markets_ctx(test_logger, 'incomplete_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', None)

        assert 'HANDLER_ERROR' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 9. list_markets() raising is caught, never propagates
# ---------------------------------------------------------------------------

def test_list_markets_exception_is_caught_as_handler_error(test_logger):
    """An exception raised by list_markets() is caught, not propagated, and reported as HANDLER_ERROR."""
    stub = FakeExchangeService(markets=_make_markets(5), raise_error=True)
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        # No exception should escape compute_signal - if it did, this call itself would raise.
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', None)

        assert 'HANDLER_ERROR' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 10. Empty markets list is not an error
# ---------------------------------------------------------------------------

def test_empty_markets_list_is_not_an_error(test_logger):
    """A quote filter matching nothing yields count=0/markets=[] without errors."""
    stub = FakeExchangeService(markets=[])
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('ZZZZ', 'list_markets', None)

        assert outcome.errors == {}
        assert outcome.result['count'] == 0
        assert outcome.result['markets'] == []
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 11. exclude_stable_fiat drops peg-only pairs (both legs stablecoin/fiat)
# ---------------------------------------------------------------------------

_MIXED_MARKETS = [
    {'symbol': 'BTC/USD', 'quote_volume_24h': 100, 'quote': 'USD'},     # crypto/fiat -> keep
    {'symbol': 'USDT/USDC', 'quote_volume_24h': 90, 'quote': 'USDC'},   # stable/stable -> drop
    {'symbol': 'EUR/USD', 'quote_volume_24h': 80, 'quote': 'USD'},      # fiat/fiat -> drop
    {'symbol': 'USDT/EUR', 'quote_volume_24h': 70, 'quote': 'EUR'},     # stable/fiat -> drop
    {'symbol': 'ETH/USDT', 'quote_volume_24h': 60, 'quote': 'USDT'},    # crypto/stable -> keep
    {'symbol': 'USDTUSDC', 'quote_volume_24h': 50, 'quote': 'USDC'},    # concatenated (Binance-style) -> drop
]


def test_exclude_stable_fiat_drops_peg_only_pairs(test_logger):
    """exclude_stable_fiat=True removes pairs where both legs are stablecoin/fiat, slash or concatenated symbols."""
    stub = FakeExchangeService(markets=list(_MIXED_MARKETS))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal(
            '*', 'list_markets', {'exclude_stable_fiat': True, 'top': -1})

        assert outcome.errors == {}
        symbols = {m['symbol'] for m in outcome.result['markets']}
        assert symbols == {'BTC/USD', 'ETH/USDT'}
    finally:
        ctx.close()


def test_exclude_stable_fiat_defaults_to_false(test_logger):
    """Without exclude_stable_fiat in the request, peg-only pairs are kept."""
    stub = FakeExchangeService(markets=list(_MIXED_MARKETS))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal('*', 'list_markets', {'top': -1})

        assert outcome.errors == {}
        assert outcome.result['count'] == len(_MIXED_MARKETS)
    finally:
        ctx.close()


def test_exclude_stable_fiat_non_bool_is_invalid_request(test_logger):
    """A non-boolean exclude_stable_fiat value -> INVALID_REQUEST."""
    stub = FakeExchangeService(markets=list(_MIXED_MARKETS))
    ctx = _make_markets_ctx(test_logger, 'fake_exchange', stub)
    try:
        outcome = ctx.get_signal_handler('test_markets').compute_signal(
            '*', 'list_markets', {'exclude_stable_fiat': 'yes'})

        assert 'INVALID_REQUEST' in outcome.errors
        assert outcome.result is None
    finally:
        ctx.close()
