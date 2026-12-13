"""Binary container format for AuraFit G12 (SMA / JieLi JL701N) watch faces.

This is a clean-room re-implementation of the ``smawf`` container layout, written
only from the byte layout observed in factory watch faces of the G12. It carries
no third-party code.

Layout of a ``.bin`` watch face::

    Header            <HBB>  = (num_img_info, num_blocks, dnk)
    BlockInfo[]       num_blocks x 20 bytes
    img_size_info[]   num_img_info x u32 (little-endian), one size per frame
    frames            raw frame bytes, concatenated

Each block describes one on-screen element (background, a digit font, the battery
strip, ...). ``num_imgs`` frames of a block are stored consecutively starting at
``img_id`` in the global frame list; ``img_offset`` is the absolute byte offset of
the first frame.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum


class BlockType(IntEnum):
    Preview = 1
    Background = 2
    HoursArm = 3
    MinutesArm = 4
    SecondsArm = 5
    Year = 6
    Month = 7
    Day = 8
    Hours = 9
    Minutes = 10
    Seconds = 11
    AmPm = 12
    WeekDay = 13
    Steps = 14
    HeartRate = 15
    Calories = 16
    Distance = 17
    BackgroundPiece = 22
    Animation = 23
    BatteryStrip = 24
    Weather = 25
    Temperature = 26
    WeatherForecast = 27
    TemperatureForecast = 28
    WeatherDayForecast = 29
    StepsStrip = 30
    DistanceStrip = 31
    CaloriesStrip = 32
    HeartRateStrip = 33
    DistanceLabel = 37
    Battery = 38
    HoursDigitTens = 39
    HoursDigitOnes = 40
    MinutesDigitTens = 41
    MinutesDigitOnes = 42

    def __str__(self) -> str:
        return self.name


class Align(IntEnum):
    NotSpecified = 0
    Left = 9
    Center = 10
    Right = 12


@dataclass(frozen=True)
class Header:
    num_img_info: int
    num_blocks: int
    dnk: int = 2  # format tag; factory G12 faces always use 2

    _struct = struct.Struct("<HBB")
    size = _struct.size

    def __bytes__(self) -> bytes:
        return self._struct.pack(self.num_img_info, self.num_blocks, self.dnk)

    @staticmethod
    def loads(data: bytes) -> "Header":
        return Header(*Header._struct.unpack(data[: Header.size]))


@dataclass
class BlockInfo:
    img_offset: int
    img_id: int
    width: int
    height: int
    pos_x: int
    pos_y: int
    num_imgs: int
    blocktype: BlockType
    align: Align
    compr: int = 0
    is_rgba: bool = True
    cent_x: int = 0
    cent_y: int = 0

    # img_offset, img_id, w, h, x, y, num_imgs, (is_rgba<<7|type), align, compr, cent_y, cent_x
    _struct = struct.Struct("<IHHHHHBBBBBB")
    size = _struct.size

    def __bytes__(self) -> bytes:
        return self._struct.pack(
            self.img_offset,
            self.img_id,
            self.width,
            self.height,
            self.pos_x,
            self.pos_y,
            self.num_imgs,
            (self.is_rgba << 7) | int(self.blocktype),
            int(self.align),
            self.compr,
            self.cent_y,
            self.cent_x,
        )

    @staticmethod
    def loads(data: bytes) -> "BlockInfo":
        (off, img_id, w, h, x, y, n, type_byte, align, compr, cy, cx) = (
            BlockInfo._struct.unpack(data[: BlockInfo.size])
        )
        return BlockInfo(
            img_offset=off,
            img_id=img_id,
            width=w,
            height=h,
            pos_x=x,
            pos_y=y,
            num_imgs=n,
            blocktype=BlockType(type_byte & 0x7F),
            align=Align(align),
            compr=compr,
            is_rgba=bool(type_byte & 0x80),
            cent_x=cx,
            cent_y=cy,
        )


@dataclass
class WatchFaceMeta:
    header: Header
    blocks: list[BlockInfo]
    img_sizes: list[int]

    def __bytes__(self) -> bytes:
        return (
            bytes(self.header)
            + b"".join(bytes(b) for b in self.blocks)
            + b"".join(int(s).to_bytes(4, "little") for s in self.img_sizes)
        )

    @staticmethod
    def loads(data: bytes) -> "WatchFaceMeta":
        header = Header.loads(data)
        off = Header.size
        blocks = []
        for _ in range(header.num_blocks):
            blocks.append(BlockInfo.loads(data[off : off + BlockInfo.size]))
            off += BlockInfo.size
        sizes = [
            int.from_bytes(data[off + i * 4 : off + i * 4 + 4], "little")
            for i in range(header.num_img_info)
        ]
        return WatchFaceMeta(header, blocks, sizes)
