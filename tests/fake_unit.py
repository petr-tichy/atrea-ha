"""A minimal Modbus TCP server for wire-level tests.

It serves exactly the addresses of a raw snapshot (anything else answers "illegal
data address", like a real unit) and supports function codes 1, 2, 3, 4, 5, 6 and 16.
Unlike the in-memory mock, this exercises the real client's framing and encoding.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
import struct
from typing import Any

ILLEGAL_FUNCTION = 1
ILLEGAL_ADDRESS = 2
ILLEGAL_VALUE = 3


class FakeUnit:
    def __init__(
        self,
        snapshot: Mapping[str, Mapping[int | str, int | bool]],
        *,
        unserved: Iterable[tuple[str, int]] = (),
    ) -> None:
        self.holding = {int(a): int(v) for a, v in snapshot["holding"].items()}
        self.input = {int(a): int(v) for a, v in snapshot["input"].items()}
        self.coil = {int(a): bool(v) for a, v in snapshot["coil"].items()}
        self.discrete = {int(a): bool(v) for a, v in snapshot["discrete"].items()}
        for space, address in unserved:
            del getattr(self, space)[address]
        #: (function code, address, count or value) of every request, in order
        self.requests: list[tuple[int, int, int]] = []
        self.port = 0
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            for writer in list(self._writers):  # wait_closed() waits for clients to go
                writer.close()
            await self._server.wait_closed()

    @staticmethod
    def _error(fc: int, code: int) -> bytes:
        return bytes([fc | 0x80, code])

    def _process(self, pdu: bytes) -> bytes:
        fc = pdu[0]
        if fc in (1, 2, 3, 4):
            address, count = struct.unpack(">HH", pdu[1:5])
            self.requests.append((fc, address, count))
            spaces: dict[int, dict[int, Any]] = {
                1: self.coil,
                2: self.discrete,
                3: self.holding,
                4: self.input,
            }
            space = spaces[fc]
            if not 1 <= count <= (2000 if fc in (1, 2) else 125):
                return self._error(fc, ILLEGAL_VALUE)
            if any(a not in space for a in range(address, address + count)):
                return self._error(fc, ILLEGAL_ADDRESS)
            if fc in (1, 2):
                data = bytearray((count + 7) // 8)
                for i in range(count):
                    if space[address + i]:
                        data[i // 8] |= 1 << (i % 8)
                return bytes([fc, len(data)]) + bytes(data)
            words = b"".join(struct.pack(">H", space[address + i] & 0xFFFF) for i in range(count))
            return bytes([fc, len(words)]) + words
        if fc == 5:
            address, value = struct.unpack(">HH", pdu[1:5])
            self.requests.append((fc, address, value))
            if address not in self.coil:
                return self._error(fc, ILLEGAL_ADDRESS)
            self.coil[address] = value == 0xFF00
            return pdu[:5]
        if fc == 6:
            address, value = struct.unpack(">HH", pdu[1:5])
            self.requests.append((fc, address, value))
            if address not in self.holding:
                return self._error(fc, ILLEGAL_ADDRESS)
            self.holding[address] = value
            return pdu[:5]
        if fc == 16:
            address, count, _ = struct.unpack(">HHB", pdu[1:6])
            self.requests.append((fc, address, count))
            if any(a not in self.holding for a in range(address, address + count)):
                return self._error(fc, ILLEGAL_ADDRESS)
            for i in range(count):
                self.holding[address + i] = struct.unpack(">H", pdu[6 + 2 * i : 8 + 2 * i])[0]
            return pdu[:5]
        return self._error(fc, ILLEGAL_FUNCTION)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        try:
            while True:
                tid, pid, length, uid = struct.unpack(">HHHB", await reader.readexactly(7))
                response = self._process(await reader.readexactly(length - 1))
                writer.write(struct.pack(">HHHB", tid, pid, len(response) + 1, uid) + response)
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionResetError:
            pass
        finally:
            self._writers.discard(writer)
            writer.close()


#: (plain value, manual write target, weekly write target, control source) per parameter
CONTROL_REGISTERS = {
    "power": (10704, 10708, 10714, 10700),
    "mode": (10705, 10709, 10715, 10701),
    "t_req": (10706, 10710, 10716, 10702),
    "zone": (10707, 10711, 10717, 10703),
}


class FakeRD5(FakeUnit):
    """A ``FakeUnit`` that also follows the PDF's control rules.

    The plain register (H10704-H10707, read only on the real unit) takes the value that
    is written to ``<p>_set`` while the source is manual, the value in ``<p>_set`` once 0
    (manual) is written to ``src_<p>``, and the value in ``<p>_req`` once 2 is.
    ``<p>_req`` itself is read only, as writing it does nothing on the real unit.
    """

    def _process(self, pdu: bytes) -> bytes:
        response = super()._process(pdu)
        if response[0] & 0x80:
            return response
        if pdu[0] == 6:
            self._follow(struct.unpack(">H", pdu[1:3])[0])
        elif pdu[0] == 16:
            address, count, _ = struct.unpack(">HHB", pdu[1:6])
            for written in range(address, address + count):
                self._follow(written)
        return response

    def _follow(self, address: int) -> None:
        for plain, manual, weekly, source in CONTROL_REGISTERS.values():
            if address in (manual, source) and self.holding[source] == 0:
                self.holding[plain] = self.holding[manual]
            elif address == source and self.holding[source] == 2:
                self.holding[plain] = self.holding[weekly]
