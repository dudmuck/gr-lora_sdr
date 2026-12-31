#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Makes a LoRaWAN gateway out of an SDR and Basic Station.

This program receives and sends with the radio. The station connects to its socket, passes on the channels that the network
server wants, and gets the received frames. Frames to send come back with the time when they have to start. The station needs
the variant "sdr", in which src/lgwsdr.c takes the place of the driver for the SX1301. Set the parameter "device" in its
station.conf to the path of the socket.

    python3 -m gnuradio.lora_sdr.station_bridge /run/user/1000/lora_radio --tx-gain 30 --tx-freq 925.4e6

It only transmits if there is a gain for it. One station can be connected at a time.
"""

import argparse
import os
import select
import signal
import socket
import stat
import struct
import sys
import threading
import time

import pmt
from gnuradio import blocks, gr

from . import lora_sdr_python as lora_sdr
from .lora_sdr_lora_rx_multi_channel import lora_sdr_lora_rx_multi_channel
from .lora_sdr_soapy_radio import lora_sdr_soapy_radio

SECOND = 10 ** 9  # all times are in ns

# The messages, one per packet of the socket, in the byte order of the computer. Keep them the same as in src/lgwsdr.c.
VERSION = 1
START, SEND, STARTED, CLOCK, FRAME, NOT_SENT = 1, 2, 17, 18, 19, 20
START_FORMAT = struct.Struct("=4I 30I")  # type, version, sync word, number of channels, 10 x (frequency, bandwidth, SFs)
SEND_FORMAT = struct.Struct("=5I f 2H 4B 256s")  # type, id, count, frequency, bandwidth, dBm, preamble, size, SF, CR, invert, CRC, payload
STARTED_FORMAT = struct.Struct("=2I 120s")  # type, ok, text
CLOCK_FORMAT = struct.Struct("=I i 2q")  # type, drift in ppb, time of the computer, counter
FRAME_FORMAT = struct.Struct("=4I 2f H 4B H 256s")  # type, count, frequency, bandwidth, dBm, SNR, size, channel, SF, CR, status, 0, payload
NOT_SENT_FORMAT = struct.Struct("=2I 56s")  # type, id, text
CRC_OK, CRC_BAD, NO_CRC = 0x10, 0x11, 0x01  # status of the SX1301

FIRST_COUNT = 1 << 28  # The counter has 32 bits. The station expects a small value at the start.
CLOCK_INTERVAL = SECOND // 4
RADIO_TIMEOUT = 3 * SECOND  # without samples
LONGEST_WAIT = 2 * SECOND  # from getting a frame to its start. Others come after it, so it must not block the transmitter for long.


class ClockComparison:
    """How the time of the radio relates to the one of the computer

    The computer gets the time of the radio with the samples, so always too late, and by a different amount each time. The
    smallest delays are nearly constant. A line below all of them that touches them gives the difference and the drift."""

    WINDOW, N_WINDOWS = SECOND // 2, 60
    LARGEST_DRIFT = 6e-5  # more than the crystals have. Limits the error as long as there are only a few windows.

    def __init__(self):
        self.best = []  # (radio time, delay) with the smallest delay of each window
        self.window = None

    def add(self, host_time, radio_time):
        window, point = radio_time // self.WINDOW, (radio_time, host_time - radio_time)
        if window != self.window:
            self.window = window
            self.best = self.best[-self.N_WINDOWS + 1:] + [point]
        elif point[1] < self.best[-1][1]:
            self.best[-1] = point

    def result(self, host_time):
        """Time of the radio at a time of the computer, and how much faster the radio is"""
        t0, d0 = self.best[0]
        points = [(t - t0, d - d0) for t, d in self.best]
        slope = max(-self.LARGEST_DRIFT, min(self._slope(points), self.LARGEST_DRIFT))
        delay = min(d - slope * t for t, d in points)
        # host_time - t0 - d0 = t + delay + slope * t
        return t0 + round((host_time - t0 - d0 - delay) / (1 + slope)), 1 / (1 + slope) - 1

    @staticmethod
    def _slope(points):
        """Of the lower convex hull at the mean of all times. This is the line with the smallest distance from all points."""
        hull = []
        for t, d in points:
            while len(hull) > 1 and (hull[-1][1] - hull[-2][1]) * (t - hull[-2][0]) >= (d - hull[-2][1]) * (hull[-1][0] - hull[-2][0]):
                hull.pop()
            hull.append((t, d))
        mean = sum(t for t, _ in points) / len(points)
        return next(((d2 - d1) / (t2 - t1) for (t1, d1), (t2, d2) in zip(hull, hull[1:]) if t2 >= mean), 0)


class _Frames(gr.basic_block):
    """The message ports of the bridge. A function for received frames and one for reports about sent ones."""

    def __init__(self, on_frame, on_report):
        gr.basic_block.__init__(self, "station_bridge", None, None)
        self.functions = {"pdu": on_frame, "tx_status": on_report}
        for port, handler in (("pdu", self._pdu), ("tx_status", self._tx_status)):
            self.message_port_register_in(pmt.intern(port))
            self.set_msg_handler(pmt.intern(port), handler)
        self.message_port_register_out(pmt.intern("out"))

    def _pdu(self, message):
        self.functions["pdu"](pmt.to_python(pmt.car(message)), bytes(pmt.u8vector_elements(pmt.cdr(message))))

    def _tx_status(self, message):
        self.functions["tx_status"](pmt.to_python(message))

    def send(self, payload, info):
        self.message_port_pub(pmt.intern("out"), pmt.cons(pmt.to_pmt(info), pmt.init_u8vector(len(payload), list(payload))))


def _nanoseconds(time_tuple):
    return time_tuple[0] * SECOND + round(time_tuple[1] * SECOND)


def radio_settings(channels, samp_rate=None):
    """Center frequency and sampling rate for channels (frequency, bandwidth, SFs). samp_rate: the only one that is possible"""
    if not channels:
        raise ValueError("the station has no channels")
    low, high = min(freq - bw / 2 for freq, bw, _ in channels), max(freq + bw / 2 for freq, bw, _ in channels)
    for rate in [samp_rate] if samp_rate else [n * 1000000 for n in (1, 2, 4, 8, 16)]:
        room = 0.8 * rate - (high - low)  # The filters of the radio take away the edges.
        if room >= 0 and all(rate % bw == 0 for _, bw, _ in channels):
            break
    else:
        raise ValueError(f"no sampling rate for channels from {low / 1e6:.3f} to {high / 1e6:.3f} MHz")
    # Many radios have a spurious signal in the middle. It should be in a gap, but it doesn't matter much for a wide channel.
    step, middle = 12500, round((low + high) / 2)
    n = int(room / 2 / step)

    def quality(center):
        gap = min((abs(center - freq) - bw / 2 for freq, bw, _ in channels if bw < 500000), default=0)
        return min(gap, 3 * step), -abs(center - middle)
    return max((middle + i * step for i in range(-n, n + 1)), key=quality), rate


class StationBridge:
    """Radio for one Basic Station. run() returns after stop(). It raises a RuntimeError if the radio fails. The flowgraph still runs
    then, because stopping it could take forever. End the program with os._exit().

    path: of the socket
    device: an opened SoapySDR.Device
    samp_rate: samples per second. None for the lowest one that is enough for the channels of the station.
    rx_gain, tx_gain: in dB. Without tx_gain, nothing is sent. The power that the station wants is ignored.
    tx_freq: the middle of all frequencies on which the station sends, None for the middle of the received channels
    tx_bandwidth: of the analog filter in Hz. It has to cover twice the largest distance from tx_freq.
    amplitude: of the sent signal, 1 at most
    rssi_offset: what to add to the power of the samples (0 dB for amplitude 1) for the power at the antenna in dBm. None for
        -1 - rx_gain, which is right within 2 dB for a LimeSDR Mini 2 at 915 MHz with 30 to 55 dB (antenna LNAW).
    log: function for one line of text
    radio_args: more parameters of lora_sdr_soapy_radio
    """

    def __init__(self, path, device, samp_rate=None, rx_gain=40, tx_gain=None, tx_freq=None, tx_bandwidth=10e6, amplitude=0.5,
                 rssi_offset=None, log=print, **radio_args):
        self.path, self.device, self.samp_rate, self.rx_gain, self.tx_gain = path, device, samp_rate, rx_gain, tx_gain
        self.tx_freq, self.tx_bandwidth, self.amplitude = tx_freq, tx_bandwidth, amplitude
        self.rssi_offset = -1 - rx_gain if rssi_offset is None else rssi_offset
        self.log, self.radio_args = log, radio_args
        self.plan = self.flowgraph = self.station = None
        self.lock = threading.Lock()  # for the station and the sent frames, which the threads of GNU Radio use as well
        self.sending = {}  # start time: id, of frames without a report
        self.n_received = self.n_sent = self.n_not_sent = 0
        self.stopped = False
        self.listener = self._listen(path)

    @staticmethod
    def _listen(path):
        new = path + ".new"
        for name in path, new:  # They are deleted, so they must not be anything else, such as station.conf by mistake.
            if os.path.lexists(name) and not stat.S_ISSOCK(os.lstat(name).st_mode):
                raise RuntimeError(f"{name} exists and isn't a socket")
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        if os.path.exists(path):
            try:
                listener.connect(path)
            except ConnectionRefusedError:
                os.unlink(path)  # left over from a program that has ended
            else:
                raise RuntimeError(f"another program already uses {path}")
            finally:
                listener.close()
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        # The path appears when the station can connect. If the first try fails, it waits 10 s.
        if os.path.exists(new):
            os.unlink(new)
        listener.bind(new)
        os.chmod(new, 0o600)  # who can connect can transmit
        listener.listen()
        os.rename(new, path)
        return listener

    def stop(self):
        self.stopped = True

    def run(self):
        try:
            self._run()
            self._stop_radio()
        finally:
            self._disconnect("the program ends")
            self.listener.close()
            if os.path.exists(self.path):
                os.unlink(self.path)

    def _run(self):
        while not self.stopped:
            ready = select.select([self.listener] + ([self.station] if self.station else []), [], [], 0.005)[0]
            if self.station in ready:  # first, because it may be the end of the connection
                self._read()
            if self.listener in ready:
                self._accept()
            if self.flowgraph:
                self._compare_clocks()

    # Station

    def _accept(self):
        connection, _ = self.listener.accept()
        if self.station and self.epoch is not None:
            connection.settimeout(0.1)
            try:
                connection.recv(1024)  # If something is left unread, the answer doesn't arrive.
                connection.send(STARTED_FORMAT.pack(STARTED, 0, b"another station is connected"))
            except OSError:
                pass
            connection.close()
        else:
            with self.lock:
                if self.station:
                    self.station.close()
                self.station, self.epoch = connection, None  # not started yet

    def _disconnect(self, reason):
        with self.lock:
            if self.station:
                self.station.close()
                self.station = None
                self.log(f"station disconnected: {reason}")

    def _read(self):
        try:
            message = self.station.recv(1024)
        except OSError as error:
            return self._disconnect(error)
        if not message:
            return self._disconnect("closed")
        kind = struct.unpack_from("=I", message)[0] if len(message) >= 4 else None
        if kind == START and len(message) == START_FORMAT.size and self.epoch is None:
            self._start(*START_FORMAT.unpack(message)[1:])
        elif kind == SEND and len(message) == SEND_FORMAT.size and self.epoch is not None:
            self._send(*SEND_FORMAT.unpack(message)[1:])
        else:
            self._disconnect(f"unknown message of type {kind} with {len(message)} bytes")

    def _write(self, message):
        """Only with the lock"""
        try:
            self.station.send(message, socket.MSG_DONTWAIT)
        except BlockingIOError:
            self.log("the station doesn't read its messages, one is lost")
        except OSError:
            pass  # run() gets the same error when it reads

    def _start(self, version, sync_word, n_channels, *channels):
        channels = [channels[i:i + 3] for i in range(0, 3 * n_channels, 3)]
        plan = (sync_word, tuple((freq, bw, tuple(sf for sf in range(5, 13) if sfs >> sf & 1)) for freq, bw, sfs in channels))
        try:
            if version != VERSION:
                raise ValueError(f"the station uses version {version} of the messages, not {VERSION}")
            if plan != self.plan:
                self._stop_radio()
                self._start_radio(*plan)
                self.plan = plan
        except (RuntimeError, ValueError) as error:
            with self.lock:
                self._write(STARTED_FORMAT.pack(STARTED, 0, str(error).encode()[:119]))
            if isinstance(error, RuntimeError):
                raise  # A new start of the program is the best chance for the radio.
            return self._disconnect(error)
        with self.lock:
            # A whole number of us, so that count and time can be converted without an error
            self.epoch = self.clocks.result(time.monotonic_ns())[0] // 1000 * 1000 - FIRST_COUNT * 1000
            self._write(STARTED_FORMAT.pack(STARTED, 1, b""))
            self._write_clock()  # The station needs it before the first frame, which can come as soon as the lock is free.
            self.last_clock = self.last_radio_time
        self.log(f"station connected, {n_channels} channels")

    def _send(self, number, count, freq, bw, power, preamble, size, sf, cr, invert, crc, payload):
        # How far the start is away from now, with the 32 bits of the counter
        now = (self.clocks.result(time.monotonic_ns())[0] - self.epoch) // 1000
        start = self.epoch + 1000 * (now + (count - now + (1 << 31)) % (1 << 32) - (1 << 31))
        error = None
        if self.tx_gain is None:
            error = "the transmitter is off"
        elif (preamble, cr, invert, crc) != (8, 1, 1, 0):
            error = "only for preamble 8, CR 4/5, inverted, no CRC"
        elif not 5 <= sf <= 12 or not bw or self.radio_rate % bw or not 1 <= size <= 255:
            error = f"SF{sf}, {bw} Hz or {size} bytes not possible"
        elif not 0 < start - self.epoch - 1000 * now < LONGEST_WAIT:
            error = "wrong time"  # for example, an answer to a frame from before the station has connected again
        text = f"SF{sf} {bw / 1e3:g} kHz, {freq / 1e6:.3f} MHz, {size} bytes, handed over {(start / 1000 - self.epoch / 1000 - now) / 1e3:.1f} ms ahead"
        with self.lock:
            if error:
                return self._not_sent(number, error, text)
            self.sending[start] = number, text
        self.frames.send(payload[:size], {"sf": sf, "bw": bw, "center_freq": float(freq), "tx_time": (start // SECOND, start % SECOND / SECOND)})

    def _not_sent(self, number, error, text):
        """Only with the lock"""
        self.n_not_sent += 1
        self.log(f"not sent: {error} ({text})")
        if self.station:
            self._write(NOT_SENT_FORMAT.pack(NOT_SENT, number, error.encode()[:55]))

    # Radio

    def _start_radio(self, sync_word, channels):
        center, rate = radio_settings(channels, self.samp_rate)
        transmit = self.tx_gain is not None
        flowgraph, self.radio_rate, self.clocks = gr.top_block("station_bridge"), rate, ClockComparison()
        radio_args = dict(rx_freq=center, rx_gain=self.rx_gain, transmit=transmit)
        if transmit:
            radio_args.update(tx_freq=self.tx_freq or center, tx_gain=self.tx_gain, tx_bandwidth=self.tx_bandwidth)
        self.radio = lora_sdr_soapy_radio(device=self.device, samp_rate=rate, **radio_args, **self.radio_args)
        self.receiver = lora_sdr_lora_rx_multi_channel(rate, center, channels, print_rx=False, sync_word=[sync_word], soft_decoding=True)
        self.frames = _Frames(self._on_frame, self._on_report)
        flowgraph.connect(self.radio, self.receiver)
        flowgraph.msg_connect((self.receiver, "pdu"), (self.frames, "pdu"))
        flowgraph.msg_connect((self.radio, "tx_status"), (self.frames, "tx_status"))
        if transmit:
            self.transmitter = lora_sdr.frame_tx(samp_rate=rate, has_crc=False, invert_iq=True, sync_word=[sync_word])
            flowgraph.connect(self.transmitter, blocks.multiply_const_cc(self.amplitude), self.radio)
            flowgraph.msg_connect((self.frames, "out"), (self.transmitter, "in"))
        flowgraph.start()
        self.flowgraph = flowgraph
        self.last_radio_time, self.last_progress = None, time.monotonic_ns()
        while self.radio.source.clock.sample_time is None:
            if time.monotonic_ns() > self.last_progress + RADIO_TIMEOUT:
                raise RuntimeError("the radio gives no samples")
            time.sleep(0.01)
        # The first times have to be good, because the station only accepts small corrections later.
        settled = time.monotonic_ns() + SECOND
        while time.monotonic_ns() < settled:
            self._compare_clocks()
            time.sleep(0.0002)
        self.log(f"radio started: {center / 1e6:.3f} MHz, {rate / 1e6:g} MS/s, transmitter {'on' if transmit else 'off'}")

    def _stop_radio(self):
        if self.flowgraph:
            self.flowgraph.stop()
            self.flowgraph.wait()
            self.log(f"radio stopped: {self.n_received} frames received, {self.n_sent} sent, {self.n_not_sent} not sent, "
                     f"{self.radio.source.n_lost} samples lost")
            if self.tx_gain is not None:
                self.radio.set_tx_gain(0)
            self.radio.close()
        self.plan = self.flowgraph = None
        self.sending.clear()

    def _compare_clocks(self):
        radio_time = self.radio.source.clock.now()
        host_time = time.monotonic_ns()
        if radio_time == self.last_radio_time:
            if host_time > self.last_progress + RADIO_TIMEOUT:
                raise RuntimeError("the radio has stopped")
            return
        self.last_radio_time, self.last_progress = radio_time, host_time
        self.clocks.add(host_time, radio_time)
        with self.lock:
            if self.station and self.epoch is not None and radio_time >= self.last_clock + CLOCK_INTERVAL:
                self.last_clock = radio_time
                self._write_clock()

    def _write_clock(self):
        """Only with the lock"""
        host_time = time.monotonic_ns()
        now, drift = self.clocks.result(host_time)
        self._write(CLOCK_FORMAT.pack(CLOCK, round(drift * 1e9), host_time, now - self.epoch))

    # These are called by the threads of GNU Radio.

    def _on_frame(self, info, payload):
        with self.lock:
            if not self.station or self.epoch is None or "end_time" not in info:
                return
            self.n_received += 1
            count = round((_nanoseconds(info["end_time"]) - self.epoch) / 1000) % (1 << 32)
            status = NO_CRC if not info.get("crc", True) else CRC_OK if info.get("crc_valid") else CRC_BAD
            # The station has 8 bits for each of them.
            rssi, snr = min(max(info["power"] + self.rssi_offset, -254), 0), min(max(info["snr"], -31), 31)
            self._write(FRAME_FORMAT.pack(FRAME, count, round(info["center_freq"]), info["bw"], rssi, snr, len(payload), info["channel"],
                                          info["sf"], info["cr"], status, 0, payload))

    def _on_report(self, report):
        start = _nanoseconds(report["tx_time"])
        with self.lock:
            planned = min(self.sending, key=lambda t: abs(t - start), default=None)
            if planned is None or abs(planned - start) > 10000:  # it is rounded to a sample
                return
            number, text = self.sending.pop(planned)
            if report["result"] == "sent":
                self.n_sent += 1
                self.log(f"sent: {text}, {report['lead_time'] * 1e3:.1f} ms in the radio")
            else:
                self._not_sent(number, report["result"], text)


def main():
    parser = argparse.ArgumentParser(prog="station_bridge", description="Radio for Basic Station (variant sdr) with an SDR")
    parser.add_argument("path", help="of the socket, the same as device in station.conf")
    parser.add_argument("--device", default="driver=lime", help="arguments for SoapySDR (default: %(default)s)")
    parser.add_argument("--samp-rate", type=float, help="samples per second (default: the lowest one that is enough)")
    parser.add_argument("--rx-gain", type=float, default=40, help="in dB (default: %(default)s)")
    parser.add_argument("--rx-antenna", default="")
    parser.add_argument("--rx-bandwidth", type=float, default=0, help="of the analog filter in Hz (default: the one of the driver)")
    parser.add_argument("--rssi-offset", type=float,
                        help="dBm at the antenna for a signal of amplitude 1 (default: -1 - RX_GAIN, for a LimeSDR Mini 2 at 915 MHz)")
    parser.add_argument("--tx-gain", type=float, help="in dB. Without it, nothing is sent")
    parser.add_argument("--tx-freq", type=float, help="middle of the frequencies for sending in Hz (default: the one of the channels)")
    parser.add_argument("--tx-antenna", default="")
    parser.add_argument("--tx-bandwidth", type=float, default=10e6, help="of the analog filter in Hz (default: %(default)g)")
    args = parser.parse_args()

    import SoapySDR
    bridge = StationBridge(args.path, SoapySDR.Device(args.device), args.samp_rate and int(args.samp_rate), args.rx_gain, args.tx_gain, args.tx_freq,
                           args.tx_bandwidth, rssi_offset=args.rssi_offset, rx_antenna=args.rx_antenna, tx_antenna=args.tx_antenna,
                           rx_bandwidth=args.rx_bandwidth, log=lambda text: print(time.strftime("%T"), text, flush=True))
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: bridge.stop())
    try:
        bridge.run()
    except RuntimeError as error:
        bridge.log(f"ERROR: {error}")
        os._exit(1)  # without waiting for the threads that use the radio


if __name__ == "__main__":
    sys.exit(main())
