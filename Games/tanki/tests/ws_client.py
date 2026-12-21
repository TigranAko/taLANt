"""Минимальный WebSocket-клиент для сетевых тестов (без зависимостей)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import struct


class WSClient:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer
        self.buffer = bytearray()

    @classmethod
    async def connect(cls, host: str, port: int, path: str = "/ws") -> "WSClient":
        reader, writer = await asyncio.open_connection(host, port)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        ).encode()
        writer.write(request)
        await writer.drain()
        response = await reader.readuntil(b"\r\n\r\n")
        if b"101 Switching Protocols" not in response:
            raise RuntimeError(f"Handshake failed: {response!r}")
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        ).decode()
        if expected.encode() not in response:
            raise RuntimeError("Wrong Sec-WebSocket-Accept")
        return cls(reader, writer)

    async def send_json(self, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        if len(data) < 126:
            header.append(0x80 | len(data))
        elif len(data) < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", len(data)))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", len(data)))
        header.extend(mask)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self.writer.write(bytes(header) + masked)
        await self.writer.drain()

    async def recv(self, timeout: float = 2.0) -> tuple[int, bytes]:
        async def read_exact(size: int) -> bytes:
            return await asyncio.wait_for(self.reader.readexactly(size), timeout)

        first = await read_exact(2)
        opcode = first[0] & 0x0F
        length = first[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", await read_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await read_exact(8))[0]
        payload = await read_exact(length)
        return opcode, payload

    async def recv_json(self, timeout: float = 2.0) -> dict:
        while True:
            opcode, payload = await self.recv(timeout)
            if opcode == 0x1:
                return json.loads(payload.decode())
            if opcode == 0x8:
                raise ConnectionError("Server closed the connection")
            # ping/pong/прочее пропускаем

    async def wait_for(self, kind: str, timeout: float = 3.0) -> dict:
        async def _wait() -> dict:
            while True:
                message = await self.recv_json(timeout)
                if message.get("type") == kind:
                    return message

        return await asyncio.wait_for(_wait(), timeout)

    async def close(self) -> None:
        try:
            mask = os.urandom(4)
            self.writer.write(bytes([0x88, 0x80]) + mask)
            await self.writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except (ConnectionError, OSError):
                pass
