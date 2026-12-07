"""Read and switch the confirmed Tylö auxiliary light on channel 0."""

from __future__ import annotations

from dataclasses import dataclass

from .protobuf_fields import (
    Field,
    MalformedProtobuf,
    iter_fields,
    read_varint,
    single_field,
)

AUX_LIGHT_SLOT = 0
_AUX_LIGHT_NAME = "zusatzbeleuchtung"
_AUX_REPORT_FIELD = 2070
_DESCALING_REPORT_FIELD = 2075
_AUX_COMMAND_TAG = b"\x92\x44"  # length-delimited field 1090


@dataclass(frozen=True)
class AuxLightReport:
    active: bool
    payload: bytes
    _active_start: int
    _active_end: int


@dataclass(frozen=True)
class AuxPacketUpdate:
    reported: bool = False
    light: AuxLightReport | None = None
    descaling_reported: bool = False
    descaling_slot: int | None = None
    descaling_valid: bool = True


def _name_matches(fields: list[Field]) -> bool:
    units: list[int] = []
    for field in fields:
        if field.number != 3:
            continue
        if field.wire == 0 and isinstance(field.value, int):
            units.append(field.value)
        elif field.wire == 2 and isinstance(field.value, bytes):
            offset = 0
            while offset < len(field.value):
                unit, offset = read_varint(field.value, offset)
                units.append(unit)
        else:
            return False
    if len(units) > 20 or any(unit > 0xFFFF for unit in units):
        return False
    try:
        name = b"".join(unit.to_bytes(2, "little") for unit in units).decode("utf-16-le")
    except UnicodeDecodeError:
        return False
    return name.casefold() == _AUX_LIGHT_NAME


def _validate_timing(fields: list[Field], number: int) -> None:
    if (timing := single_field(fields, number, 2, required=False)) is None:
        return
    assert isinstance(timing.value, bytes)
    timing_fields = list(iter_fields(timing.value))
    scale = single_field(timing_fields, 10, 0)
    duration = single_field(timing_fields, 11, 0)
    assert scale is not None and duration is not None
    assert isinstance(duration.value, int)
    if scale.value not in (10, 11, 12, 13) or duration.value > 0xFFFFFFFF:
        raise MalformedProtobuf("invalid timing")


def _read_light(field: Field) -> tuple[bool, AuxLightReport | None]:
    try:
        if field.wire != 2 or not isinstance(field.value, bytes):
            raise MalformedProtobuf("invalid auxiliary wrapper")
        wrapper = list(iter_fields(field.value))
        relay = single_field(wrapper, 2, 2)
        assert relay is not None and isinstance(relay.value, bytes)
        payload = relay.value
        fields = list(iter_fields(payload))
        index = single_field(fields, 1, 0)
        assert index is not None
        if index.value != AUX_LIGHT_SLOT:
            return False, None

        connected = single_field(wrapper, 1, 0)
        function = single_field(fields, 2, 0)
        active = single_field(fields, 4, 0)
        assert connected is not None and function is not None and active is not None
        if (
            connected.value != 1
            or function.value != 11
            or active.value not in (0, 1)
            or not _name_matches(fields)
        ):
            return True, None
        _validate_timing(fields, 5)
        _validate_timing(fields, 6)
        return True, AuxLightReport(bool(active.value), payload, active.start, active.end)
    except MalformedProtobuf:
        return True, None


def _read_descaling_report(field: Field) -> int | None:
    if field.wire != 2 or not isinstance(field.value, bytes):
        raise MalformedProtobuf("invalid descaling report")
    slot = single_field(list(iter_fields(field.value)), 1, 0, required=False)
    if slot is None:
        return None
    assert isinstance(slot.value, int)
    if slot.value > 6:
        raise MalformedProtobuf("invalid descaling channel")
    return slot.value


def read_aux_light(data: bytes) -> AuxPacketUpdate:
    """Read the slot report and reservation from standalone or bundled telemetry."""
    reported = False
    light = None
    descaling_reported = False
    descaling_slot = None
    descaling_valid = True
    try:
        for field in iter_fields(data):
            if field.number == _AUX_REPORT_FIELD:
                present, candidate = _read_light(field)
                if present:
                    light = None if reported else candidate
                    reported = True
            elif field.number == _DESCALING_REPORT_FIELD:
                if descaling_reported:
                    descaling_valid = False
                else:
                    descaling_reported = True
                    try:
                        descaling_slot = _read_descaling_report(field)
                    except MalformedProtobuf:
                        descaling_valid = False
    except MalformedProtobuf as exc:
        # A truncated bundle must not turn a partial record into a valid report.
        light = None
        reported |= exc.field_number == _AUX_REPORT_FIELD
        descaling_reported |= exc.field_number == _DESCALING_REPORT_FIELD
        descaling_valid = not descaling_reported
    return AuxPacketUpdate(
        reported=reported,
        light=light,
        descaling_reported=descaling_reported,
        descaling_slot=descaling_slot if descaling_valid else None,
        descaling_valid=descaling_valid,
    )


def _encode_varint(value: int) -> bytes:
    encoded = bytearray()
    while value >= 128:
        encoded.append((value & 127) | 128)
        value >>= 7
    encoded.append(value)
    return bytes(encoded)


def encode_aux_light_command(report: AuxLightReport, active: bool) -> bytes:
    """Wrap the observed relay payload, changing only its activation field."""
    if not isinstance(active, bool):
        raise TypeError("active must be bool")
    payload = (
        report.payload[:report._active_start]
        + bytes((active,))
        + report.payload[report._active_end:]
    )
    return _AUX_COMMAND_TAG + _encode_varint(len(payload)) + payload
