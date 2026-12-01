"""Event arguments that share a description keep their own attribute names
(from XiaoMi/ha_xiaomi_home#1881)."""
# pylint: disable=protected-access
from types import SimpleNamespace
from unittest.mock import MagicMock

from custom_components.xiaomi_home.miot.miot_device import (
    MIoTEventEntity, MIoTServiceEntity, build_event_arguments_map)


def _arg(iid: int, description: str, name: str):
    return SimpleNamespace(iid=iid, description_trans=description, name=name)


# xiaomi.lock.d100e: the cloud spec has no translations, every description
# is the placeholder "NA"
LOCK_ARGS = [_arg(1, "NA", "operation-id"), _arg(2, "NA", "operation-log"),
             _arg(3, "NA", "operation-log")]


def test_unique_descriptions_are_unchanged() -> None:
    args = [_arg(1, "Operation ID", "operation-id"),
            _arg(2, "Timestamp", "timestamp")]
    assert build_event_arguments_map(args) == {
        1: "Operation ID", 2: "Timestamp"}


def test_shared_descriptions_fall_back_to_names_then_piids() -> None:
    assert build_event_arguments_map(LOCK_ARGS) == {
        1: "operation-id", 2: "operation-log_2", 3: "operation-log_3"}


def test_a_fallback_never_takes_a_unique_description() -> None:
    args = [_arg(1, "time", "a"), _arg(2, "NA", "time"), _arg(3, "NA", "b")]
    result = build_event_arguments_map(args)
    assert result[1] == "time"
    assert len(set(result.values())) == 3


class _Event(MIoTEventEntity):
    def on_event_occurred(self, name, arguments=None) -> None:
        """Replaced by a mock in the test."""


def test_event_entity_keeps_every_argument() -> None:
    """Only the last of the "NA" arguments used to reach the entity."""
    entity = _Event.__new__(_Event)  # pylint: disable=no-value-for-parameter
    entity.spec = SimpleNamespace(argument=LOCK_ARGS, description_trans="Lock")
    entity._arguments_map = build_event_arguments_map(LOCK_ARGS)
    entity.on_event_occurred = MagicMock()
    entity.async_write_ha_state = MagicMock()

    entity._MIoTEventEntity__on_event_occurred({"arguments": [
        {"piid": 1, "value": 7}, {"piid": 2, "value": 1},
        {"piid": 3, "value": 2}]}, None)
    assert entity.on_event_occurred.call_args.kwargs["arguments"] == {
        "operation-id": 7, "operation-log_2": 1, "operation-log_3": 2}

    # The cloud sends several arguments as one list
    entity._MIoTEventEntity__on_event_occurred(
        {"arguments": [{"value": [7, 1, 2]}]}, None)
    assert entity.on_event_occurred.call_args.kwargs["arguments"] == {
        "operation-id": 7, "operation-log_2": 1, "operation-log_3": 2}


def test_service_entity_keeps_every_argument() -> None:
    event = SimpleNamespace(iid=1, service=SimpleNamespace(iid=5),
                            argument=LOCK_ARGS)
    entity = MIoTServiceEntity.__new__(  # pylint: disable=no-value-for-parameter
        MIoTServiceEntity)
    entity.entity_data = SimpleNamespace(events=[event])
    entity._event_occurred_handler = MagicMock()

    entity._MIoTServiceEntity__on_event_occurred({
        "siid": 5, "eiid": 1, "arguments": [
            {"piid": 1, "value": 7}, {"piid": 3, "value": 2},
            {"piid": 9, "value": 0}]}, None)
    entity._event_occurred_handler.assert_called_once_with(
        event, {"operation-id": 7, "operation-log_3": 2})
