"""
Tests for Context / ConfigBuilder - the library's public entry point.
"""

import pytest

from quant_pulse import Context, ConfigBuilder, ConfigError, HandlerNotFound


def test_from_dict_list_shape(test_logger):
    """Context.from_dict() accepts the list-of-single-key-dict signals/services shape."""
    cfg = {
        'signals': [
            {'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'}},
        ],
        'services': [],
    }
    ctx = Context.from_dict(cfg, logger=test_logger)
    try:
        result = ctx.get_signal_handler('happy_hello').compute_signal(
            'test', 'greet', {'subject': 'World'})
        assert result.result == 'HAPPY_GREET'
        assert not result.errors
    finally:
        ctx.close()


def test_from_dict_mapping_shape(test_logger):
    """Context.from_dict() accepts the flat-mapping signals/services shape."""
    cfg = {
        'signals': {
            'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'},
        },
        'services': {},
    }
    ctx = Context.from_dict(cfg, logger=test_logger)
    try:
        result = ctx.get_signal_handler('happy_hello').compute_signal(
            'test', 'greet', {'subject': 'World'})
        assert result.result == 'HAPPY_GREET'
        assert not result.errors
    finally:
        ctx.close()


def test_both_shapes_equivalent(test_logger):
    """List and mapping shapes for the same config produce an equivalently working Context."""
    list_cfg = {
        'signals': [{'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'}}],
        'services': [],
    }
    map_cfg = {
        'signals': {'happy_hello': {'_binding': 'hello_signal', 'mood': 'happy'}},
        'services': {},
    }

    ctx_list = Context.from_dict(list_cfg, logger=test_logger)
    ctx_map = Context.from_dict(map_cfg, logger=test_logger)
    try:
        result_list = ctx_list.get_signal_handler('happy_hello').compute_signal(
            'test', 'greet', {'subject': 'World'})
        result_map = ctx_map.get_signal_handler('happy_hello').compute_signal(
            'test', 'greet', {'subject': 'World'})
        assert result_list.result == result_map.result == 'HAPPY_GREET'
    finally:
        ctx_list.close()
        ctx_map.close()


def test_config_builder_round_trip(test_logger):
    """ConfigBuilder().build() output feeds directly into Context.from_dict()."""
    cfg = (
        ConfigBuilder()
        .signal('happy_hello', 'hello_signal', mood='happy')
        .build()
    )

    ctx = Context.from_dict(cfg, logger=test_logger)
    try:
        result = ctx.get_signal_handler('happy_hello').compute_signal(
            'test', 'greet', {'subject': 'World'})
        assert result.result == 'HAPPY_GREET'
        assert not result.errors
    finally:
        ctx.close()


def test_from_dict_empty_raises_config_error(test_logger):
    """An empty config dict raises ConfigError."""
    with pytest.raises(ConfigError):
        Context.from_dict({}, logger=test_logger)


def test_service_missing_binding_raises_config_error_eagerly(test_logger):
    """
    A service missing '_service' or '_binding' fails normalize() validation and
    raises ConfigError immediately, at Context.from_dict() time.
    """
    cfg = {
        'signals': {},
        'services': {
            'broken_service': {'_service': 'cache'},  # missing '_binding'
        },
    }
    with pytest.raises(ConfigError):
        Context.from_dict(cfg, logger=test_logger)

    cfg2 = {
        'signals': {},
        'services': {
            'broken_service': {'_binding': 'CacheManager'},  # missing '_service'
        },
    }
    with pytest.raises(ConfigError):
        Context.from_dict(cfg2, logger=test_logger)


def test_signal_missing_binding_raises_handler_not_found_lazily(test_logger):
    """
    A signal profile missing '_binding' passes from_dict() (normalize() doesn't
    validate signal shape), but raises HandlerNotFound lazily when the profile
    is actually resolved via get_signal_handler().
    """
    cfg = {
        'signals': {
            'broken_signal': {'mood': 'happy'},  # no '_binding'
        },
        'services': {},
    }
    ctx = Context.from_dict(cfg, logger=test_logger)  # does not raise
    try:
        with pytest.raises(HandlerNotFound):
            ctx.get_signal_handler('broken_signal')
    finally:
        ctx.close()


def test_get_signal_handler_nonexistent_profile_raises(test_logger):
    """Resolving an unknown signal profile raises HandlerNotFound."""
    cfg = (
        ConfigBuilder()
        .signal('happy_hello', 'hello_signal', mood='happy')
        .build()
    )
    ctx = Context.from_dict(cfg, logger=test_logger)
    try:
        with pytest.raises(HandlerNotFound):
            ctx.get_signal_handler('nonexistent')
    finally:
        ctx.close()


def test_two_contexts_do_not_share_services(test_logger):
    """Two Contexts built from the same config never share service instances."""
    cfg = (
        ConfigBuilder()
        .service('cache_manager', 'cache', 'CacheManager', max_items=100, max_bytes=1024)
        .signal('happy_hello', 'hello_signal', mood='happy')
        .build()
    )

    ctx1 = Context.from_dict(cfg, logger=test_logger)
    ctx2 = Context.from_dict(cfg, logger=test_logger)
    try:
        service1 = ctx1.get_service('cache_manager')
        service2 = ctx2.get_service('cache_manager')

        assert service1 is not None
        assert service2 is not None
        assert service1 is not service2
    finally:
        ctx1.close()
        ctx2.close()


def test_hello_signal_end_to_end(test_logger):
    """End-to-end hello_signal compute with no services configured."""
    cfg = (
        ConfigBuilder()
        .signal('happy_hello', 'hello_signal', mood='happy')
        .build()
    )
    ctx = Context.from_dict(cfg, logger=test_logger)
    try:
        outcome = ctx.get_signal_handler('happy_hello').compute_signal(
            'test', 'greet', {'subject': 'World'})

        assert outcome.result == 'HAPPY_GREET'
        assert not outcome.errors
        assert outcome.computed_at is not None
    finally:
        ctx.close()


def test_close_is_idempotent(test_logger):
    """Context.close() is safe to call multiple times and shuts down services."""
    cfg = (
        ConfigBuilder()
        .service('cache_manager', 'cache', 'CacheManager', max_items=100, max_bytes=1024)
        .signal('happy_hello', 'hello_signal', mood='happy')
        .build()
    )
    ctx = Context.from_dict(cfg, logger=test_logger)

    service = ctx.get_service('cache_manager')
    assert service is not None

    # First close shuts everything down
    ctx.close()
    assert service._initialized is False

    # Second close should not raise
    ctx.close()


def test_context_manager_protocol(test_logger):
    """Context supports the `with` statement and closes on exit."""
    cfg = (
        ConfigBuilder()
        .signal('happy_hello', 'hello_signal', mood='happy')
        .build()
    )
    with Context.from_dict(cfg, logger=test_logger) as ctx:
        outcome = ctx.get_signal_handler('happy_hello').compute_signal(
            'test', 'greet', {'subject': 'World'})
        assert outcome.result == 'HAPPY_GREET'
