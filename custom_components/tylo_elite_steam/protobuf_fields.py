"""Read individual wire fields from a strict protobuf message."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass


class MalformedProtobuf(ValueError):
    """The packet contains an invalid protobuf record."""

    def __init__(self, message: str, field_number: int | None = None) -> None:
        super().__init__(message)
        self.field_number = field_number


@dataclass(frozen=True)
class Field:
    number: int
    wire: int
    value: int | bytes
    start: int
    end: int


def read_varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 64, 7):
        if offset == len(data):
            break
        byte = data[offset]
        offset += 1
        if shift == 63 and byte > 1:
            break
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
    raise MalformedProtobuf("truncated or oversized varint")


def iter_fields(data: bytes) -> Iterator[Field]:
    offset = 0
    while offset < len(data):
        tag, offset = read_varint(data, offset)
        number, wire = tag >> 3, tag & 7
        if not 0 < number < 2**29:
            raise MalformedProtobuf("invalid field number")
        try:
            if wire == 0:
                start = offset
                value, offset = read_varint(data, offset)
            elif wire in (1, 2, 5):
                if wire == 2:
                    size, offset = read_varint(data, offset)
                else:
                    size = 8 if wire == 1 else 4
                start = offset
                offset += size
                if offset > len(data):
                    raise MalformedProtobuf("field extends beyond the record")
                value = data[start:offset]
            else:
                raise MalformedProtobuf("unsupported field type")
        except MalformedProtobuf as exc:
            exc.field_number = number
            raise
        yield Field(number, wire, value, start, offset)


def single_field(
    fields: list[Field], number: int, wire: int, *, required: bool = True
) -> Field | None:
    matches = [field for field in fields if field.number == number]
    if not required and not matches:
        return None
    if len(matches) != 1 or matches[0].wire != wire:
        raise MalformedProtobuf(f"invalid field {number}")
    return matches[0]
