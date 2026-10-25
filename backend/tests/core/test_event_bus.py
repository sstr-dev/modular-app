import asyncio

import pytest
from pydantic import BaseModel, ValidationError

from app.core.event_bus import EventBus


class Payload(BaseModel):
    value: int


@pytest.fixture
def bus():
    result = EventBus()
    result.register("test.changed", Payload)
    return result


def test_registration(bus):
    bus.register("test.changed", Payload)
    with pytest.raises(ValueError):
        bus.register("test.changed", BaseModel)
    with pytest.raises(ValueError):
        bus.subscribe("unknown", lambda event, data, caller: None)
    with pytest.raises(ValueError):
        bus.register("invalid", Payload)


@pytest.mark.anyio
async def test_order_validation_and_payload_isolation(bus):
    seen = []

    def first(_event, data, _caller):
        seen.append(data.value)
        data.value = 99

    async def second(_event, data, _caller):
        await asyncio.sleep(0)
        seen.append(data.value)

    bus.subscribe("test.changed", first)
    bus.subscribe("test.changed", second)
    await bus.emit("test.changed", {"value": 3})
    assert seen == [3, 3]
    with pytest.raises(ValidationError):
        await bus.emit("test.changed", {"value": "invalid"})
    with (
        pytest.warns(UserWarning, match="Pydantic serializer warnings"),
        pytest.raises(ValidationError),
    ):
        await bus.emit("test.changed", Payload.model_construct(value="invalid"))
    assert seen == [3, 3]


@pytest.mark.anyio
async def test_scope_cleanup_and_changes_during_dispatch(bus):
    seen = []
    scope = bus.scope()

    def first(_event, _data, _caller):
        scope.close()
        bus.subscribe("test.changed", lambda event, data, caller: seen.append("next"))

    unsubscribe = bus.subscribe("test.changed", first)
    scope.subscribe("test.changed", lambda event, data, caller: seen.append("closed"))
    await bus.emit("test.changed", {"value": 1})
    assert seen == []
    unsubscribe()
    unsubscribe()
    await bus.emit("test.changed", {"value": 1})
    assert seen == ["next"]
    with pytest.raises(RuntimeError):
        scope.subscribe("test.changed", lambda event, data, caller: None)


@pytest.mark.anyio
@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
async def test_errors_propagate_and_stop_dispatch(bus, error):
    seen = []

    async def fail(_event, _data, _caller):
        raise error()

    bus.subscribe("test.changed", fail)
    bus.subscribe("test.changed", lambda event, data, caller: seen.append(event))
    with pytest.raises(error):
        await bus.emit("test.changed", {"value": 1})
    assert not seen


@pytest.mark.anyio
async def test_event_data_and_optional_caller(bus):
    received = []
    scope = bus.scope()
    scope.subscribe(
        "test.changed",
        lambda event, data, caller: received.append((event, data.value, caller)),
    )
    await bus.emit(event="test.changed", data={"value": 1})
    await scope.emit(event="test.changed", data={"value": 2}, caller="plugin.example")
    assert received == [
        ("test.changed", 1, None),
        ("test.changed", 2, "plugin.example"),
    ]
    with pytest.raises(TypeError):
        await bus.emit("test.changed", {"value": 3}, caller=object())
    assert len(received) == 2


@pytest.mark.anyio
async def test_schemaless_events_copy_nested_data_and_preserve_caller(bus):
    scope = bus.scope()
    scope.register("example.raw")
    scope.register("example.raw")
    received = []

    def mutate(_event, data, _caller):
        data["nested"]["values"].append(2)

    scope.subscribe("example.raw", mutate)
    scope.subscribe(
        "example.raw",
        lambda event, data, caller: received.append((event, data, caller)),
    )
    original = {"nested": {"values": [1]}}
    await scope.emit("example.raw", original, caller="example.function")
    assert received == [("example.raw", original, "example.function")]
    assert original == {"nested": {"values": [1]}}
    await bus.emit("example.raw", original)
    assert received[-1][2] is None
    with pytest.raises(ValueError):
        bus.register("example.raw", Payload)


@pytest.mark.anyio
@pytest.mark.parametrize("data", [None, [], "text", 1, {1: "value"}])
async def test_schemaless_events_reject_non_objects(bus, data):
    bus.register("example.raw")
    with pytest.raises(TypeError):
        await bus.emit("example.raw", data)


@pytest.mark.anyio
async def test_callerobject_identity_and_legacy_handlers(bus):
    source = object()
    seen = []

    def modern(event, data, caller, callerobject=None):
        seen.append((event, data.value, caller, callerobject))

    bus.subscribe("test.changed", modern)
    bus.subscribe("test.changed", lambda event, data, caller: seen.append("legacy"))
    await bus.scope().emit(
        "test.changed", {"value": 7}, caller="test", callerobject=source
    )
    assert seen[0] == ("test.changed", 7, "test", source)
    assert seen[0][3] is source
    assert seen[1] == "legacy"
    await bus.emit("test.changed", {"value": 8})
    assert seen[2][3] is None


@pytest.mark.anyio
async def test_cleanup_dispatch_continues_after_handler_failure(bus):
    seen = []

    def fail(_event, _data, _caller):
        raise RuntimeError("failure")

    bus.subscribe("test.changed", fail)
    bus.subscribe("test.changed", lambda event, data, caller: seen.append(data.value))
    await bus.emit("test.changed", {"value": 1}, continue_on_error=True)
    assert seen == [1]
