"""Decode the steam controller's water, operating and service reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .protobuf_fields import Field, MalformedProtobuf, iter_fields, single_field

_INTEGER_VALUES = 2010
_OPERATING_STATE = 2050
_ERROR_LOG = 2080
_ENUM_VALUES = 2100
_CLEANUP_COUNT = 31
_UINT32_MAX = (1 << 32) - 1
_TYLO_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)
ERROR_LOG_SLOT_COUNT = 32

_WATER_LEVELS = {10: "low", 11: "medium", 12: "high", 13: "undetermined"}
_OPERATING_STATES = {
    10: "off",
    11: "steam",
    12: "standby",
    13: "drying",
    14: "cleaning",
    15: "descaling",
}
WATER_LEVEL_OPTIONS = tuple(_WATER_LEVELS.values())
OPERATING_STATE_OPTIONS = tuple(_OPERATING_STATES.values())


@dataclass(frozen=True)
class ErrorLogEntry:
    index: int
    code: int | None
    raised_at: str | None
    acknowledged: bool | None
    board: int | None


@dataclass(frozen=True)
class SteamDiagnosticsUpdate:
    tank_water_level: str | None = None
    operating_state: str | None = None
    cleanup_count: int | None = None
    error_slots: dict[int, ErrorLogEntry | None] = field(default_factory=dict)


def _value(fields: list[Field], number: int) -> int | None:
    match = single_field(fields, number, 0, required=False)
    if match is None:
        return None
    assert isinstance(match.value, int)
    return match.value


def _read_error(fields: list[Field]) -> tuple[int, ErrorLogEntry | None] | None:
    index, valid = _value(fields, 1), _value(fields, 2)
    if index is None or index >= ERROR_LOG_SLOT_COUNT or valid not in (0, 1):
        return None
    if valid == 0:
        return index, None

    raised_ms = _value(fields, 3)
    code = _value(fields, 4)
    acknowledge = _value(fields, 5)
    board = _value(fields, 6)
    if (
        (code is not None and code > _UINT32_MAX)
        or (board is not None and board > _UINT32_MAX)
        or acknowledge not in (None, 0, 1)
    ):
        return None
    raised_at = None
    if raised_ms is not None:
        try:
            raised_at = (_TYLO_EPOCH + timedelta(milliseconds=raised_ms)).isoformat()
        except OverflowError:
            pass

    acknowledged = None if acknowledge is None else bool(acknowledge)
    return index, ErrorLogEntry(index, code, raised_at, acknowledged, board)


def read_steam_diagnostics(data: bytes) -> SteamDiagnosticsUpdate:
    """Return changes present in one complete telemetry datagram."""
    try:
        packet = list(iter_fields(data))
    except MalformedProtobuf:
        return SteamDiagnosticsUpdate()

    water_level = None
    operating_state = None
    cleanup_count = None
    error_slots: dict[int, ErrorLogEntry | None] = {}
    for report in packet:
        if report.number not in (_INTEGER_VALUES, _OPERATING_STATE, _ERROR_LOG, _ENUM_VALUES):
            continue
        if report.wire != 2 or not isinstance(report.value, bytes):
            continue
        try:
            fields = list(iter_fields(report.value))
            if report.number == _ENUM_VALUES:
                water_level = _WATER_LEVELS.get(_value(fields, 12) or 0, water_level)
            elif report.number == _OPERATING_STATE:
                operating_state = _OPERATING_STATES.get(
                    _value(fields, 11) or 0, operating_state
                )
            elif report.number == _INTEGER_VALUES:
                if _value(fields, 1) == _CLEANUP_COUNT:
                    count = _value(fields, 2)
                    if count is not None and count < _UINT32_MAX:
                        cleanup_count = count
            elif parsed := _read_error(fields):
                index, error = parsed
                error_slots[index] = error
        except MalformedProtobuf:
            continue
    return SteamDiagnosticsUpdate(water_level, operating_state, cleanup_count, error_slots)
