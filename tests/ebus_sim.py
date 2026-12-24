"""A simulated eBUS, seen from ebusd as a plain network adapter (`-d host:port`).

The simulator plays the bus and the slaves on it: it echoes every byte ebusd sends, sends the SYN symbols of an idle bus,
and answers the telegrams ebusd sends to a slave with what `unit.answer()` returns. Nothing here knows about Brink.
"""

import select
import socket
import threading
import time

SYN = 0xAA
ESC = 0xA9
ACK = 0x00
NAK = 0xFF
BROADCAST = 0xFE


def crc8(data: bytes) -> int:
    """CRC of the eBUS specification (polynomial 0x9B), over the bytes as they are sent, so after escaping."""
    crc = 0
    for byte in data:
        for _ in range(8):
            crc = ((crc << 1) ^ 0x9B) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
        crc ^= byte
    return crc


def escape(data: bytes) -> bytes:
    out = bytearray()
    for byte in data:
        if byte == ESC:
            out += bytes([ESC, 0x00])
        elif byte == SYN:
            out += bytes([ESC, 0x01])
        else:
            out.append(byte)
    return bytes(out)


def is_master(address: int) -> bool:
    def part(nibble: int) -> bool:
        return nibble in (0x0, 0x1, 0x3, 0x7, 0xF)
    return part(address >> 4) and part(address & 0x0F)


class Telegram:
    """What a master sent: source, destination, primary and secondary command, data."""

    def __init__(self, qq: int, zz: int, pb: int, sb: int, data: bytes):
        self.qq = qq
        self.zz = zz
        self.pb = pb
        self.sb = sb
        self.data = data

    def __str__(self) -> str:
        return f'{self.qq:02x}{self.zz:02x}{self.pb:02x}{self.sb:02x}{len(self.data):02x}{self.data.hex()}'


class BusSimulator:
    """`unit.answer(telegram)` returns the data bytes of the slave's answer, or None when no slave would answer."""

    def __init__(self, unit, syn_interval: float = 0.004, give_up: float = 0.2):
        self.unit = unit
        self.syn_interval = syn_interval
        self.give_up = give_up  # after this silence an unfinished telegram is dropped
        self.error: str | None = None  # why the simulator stopped, if it did
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(1)
        self.port: int = self.server.getsockname()[1]
        self.log: list[tuple[Telegram, bytes | None]] = []  # every telegram and its answer, for the checks
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        self.server.close()

    def take_log(self) -> list[tuple[Telegram, bytes | None]]:
        with self.lock:
            log, self.log = self.log, []
        return log

    def _serve(self) -> None:
        self.server.settimeout(0.2)
        while not self._stop.is_set():
            try:
                connection, _ = self.server.accept()
            except socket.timeout:
                continue
            with connection:
                connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                try:
                    self._talk(connection)
                except OSError:
                    pass  # ebusd closed the connection; it may come back
                except Exception as error:  # a mistake in the simulated device must show up in the report, not as a silent bus
                    self.error = f'{type(error).__name__}: {error}'
                    return

    def _talk(self, connection: socket.socket) -> None:
        frame = bytearray()  # the unescaped bytes of the telegram being received
        raw = bytearray()  # the same as sent, for the CRC
        escaped = False
        expect_ack = False
        last_sent = last_received = time.monotonic()
        while not self._stop.is_set():
            readable, _, _ = select.select([connection], [], [], self.syn_interval)
            now = time.monotonic()
            if not readable:
                if (frame or expect_ack) and now - last_received > self.give_up:
                    # the master gave up in the middle of a telegram; on a real bus the SYN generator then frees the bus
                    frame.clear()
                    raw.clear()
                    escaped = expect_ack = False
                if not frame and not expect_ack and now - last_sent >= self.syn_interval:
                    connection.sendall(bytes([SYN]))
                    last_sent = now
                continue
            chunk = connection.recv(256)
            if not chunk:
                return
            last_received = now
            for byte in chunk:
                out = bytearray([byte])  # the echo every sender sees on the bus
                if byte == SYN:
                    frame.clear()
                    raw.clear()
                    escaped = expect_ack = False
                elif expect_ack:
                    expect_ack = False
                else:
                    if escaped:
                        frame.append(ESC if byte == 0x00 else SYN)
                        escaped = False
                    elif byte == ESC:
                        escaped = True
                    else:
                        frame.append(byte)
                    raw.append(byte)
                    if not escaped and len(frame) >= 5 and len(frame) == 6 + frame[4]:
                        out += self._answer(bytes(frame), bytes(raw))
                        expect_ack = len(out) > 2
                        frame.clear()
                        raw.clear()
                connection.sendall(bytes(out))
                last_sent = time.monotonic()

    def _answer(self, frame: bytes, raw: bytes) -> bytes:
        crc_length = 2 if frame[-1] in (ESC, SYN) else 1
        if crc8(raw[:-crc_length]) != frame[-1]:
            return bytes([NAK])
        telegram = Telegram(frame[0], frame[1], frame[2], frame[3], frame[5:-1])
        if telegram.zz == BROADCAST:
            answer = None
            out = b''
        elif is_master(telegram.zz):
            answer = None
            out = bytes([ACK])
        else:
            answer = self.unit.answer(telegram)
            if answer is None:
                out = b''  # nobody there: ebusd runs into its timeout
            else:
                body = escape(bytes([len(answer)]) + answer)
                out = bytes([ACK]) + body + escape(bytes([crc8(body)]))
        with self.lock:
            self.log.append((telegram, answer))
        return out
