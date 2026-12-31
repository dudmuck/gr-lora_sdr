# -*- coding: utf-8 -*-
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""SDR with SoapySDR driver, made for the LimeSDR: the time of the samples stays right, and bursts are sent at a given time."""

import time

import numpy as np
import pmt
from gnuradio import gr

# From SoapySDR/Constants.h and Errors.h. SoapySDR is only imported when a radio is used.
TX, RX = 0, 1
END_BURST, HAS_TIME = 2, 4
TIMEOUT, OVERFLOW, TIME_ERROR = -1, -4, -6
SECOND = 10 ** 9


class _Clock:
    """Time of the radio in ns"""

    def __init__(self, device):
        self.device, self.rate = device, device.getSampleRate(RX, 0)
        self.sample_time = None  # of the first sample in any received packet. None as long as there is none

    def now(self):
        """Only while the radio receives: the driver of the LimeSDR sets the time to 0 when it is asked before that."""
        return self.device.getHardwareTime()

    def grid(self, time_ns):
        """Next time that belongs to a sample, and if this sample has an odd number, counted from the start of a packet. The
        driver rounds to its samples. Without this, it could round the parts of a burst in different directions."""
        start = self.sample_time
        n = self.samples(time_ns - start)
        return start + self.duration(n), n % 2

    def samples(self, duration_ns):
        return round(duration_ns * self.rate / SECOND)

    def duration(self, n_samples):
        return round(n_samples * SECOND / self.rate)


class _Source(gr.sync_block):
    """Samples with an rx_time tag at the start and after each gap. Also reports what became of the bursts."""

    def __init__(self, device, clock, packet_size):
        gr.sync_block.__init__(self, "soapy_radio_source", None, [np.complex64])
        self.device, self.clock = device, clock
        self.stream = device.setupStream(RX, "CF32", [0])
        self.packet = np.zeros(packet_size or device.getStreamMTU(self.stream), np.complex64)
        self.sink = None  # for the reports
        self.block_size = clock.samples(SECOND // 200)  # 5 ms, to save computing time
        self.message_port_register_out(pmt.intern("tx_status"))

    def start(self):
        self.rest = self.packet[:0]  # received, but no space in the output yet
        self.next_time = None  # of the first sample after the packet
        self.new_time = None  # of the first sample in the packet, if it has to be given out
        self.n_gaps = self.n_lost = 0
        self.device.activateStream(self.stream)
        return True

    def stop(self):
        self.device.deactivateStream(self.stream)
        self.clock.sample_time = None
        return True

    def _read(self, timeout_us):
        """Get the next packet. The time of a read is the one of its first sample. The driver of the LimeSDR joins packets
        when more than one is read, even if others are missing between them. Therefore only one at a time. Returns the number of
        samples or an error."""
        result = self.device.readStream(self.stream, [self.packet], len(self.packet), timeoutUs=timeout_us)
        if result.ret == OVERFLOW:  # not from every driver
            self.next_time = None
        if result.ret <= 0:
            return result.ret
        if result.flags & HAS_TIME:
            lost = self.clock.samples(result.timeNs - self.next_time) if self.next_time is not None else None
            if lost != 0:
                self.new_time = result.timeNs
                if lost is not None:
                    self.n_gaps += 1
                    self.n_lost += lost
                    self.logger.warn(f"{lost} samples lost at {result.timeNs / SECOND:.6f} s")
            self.next_time = result.timeNs + self.clock.duration(result.ret)
            self.clock.sample_time = result.timeNs
        self.rest = self.packet[:result.ret]
        return result.ret

    def work(self, input_items, output_items):
        out, n, last_try = output_items[0], 0, time.monotonic() + 0.4
        while n < len(out):
            if not len(self.rest):
                result = self._read(0 if n >= self.block_size else 10000 if n else 100000)
                # When this function returns 0, GNU Radio waits 250 ms before the next call. The buffer of the radio could run over
                # again in this time, and so on. But the flowgraph can only stop after a return.
                if result <= 0:
                    if not n and result in (TIMEOUT, OVERFLOW) and time.monotonic() < last_try:
                        continue
                    break
            if self.new_time is not None:
                value = pmt.make_tuple(pmt.from_uint64(self.new_time // SECOND), pmt.from_double(self.new_time % SECOND / SECOND))
                self.add_item_tag(0, self.nitems_written(0) + n, pmt.intern("rx_time"), value)
                self.new_time = None
            m = min(len(self.rest), len(out) - n)
            out[n:n + m] = self.rest[:m]
            self.rest = self.rest[m:]
            n += m
        if self.sink:
            for report in self.sink.reports():
                self.message_port_pub(pmt.intern("tx_status"), pmt.to_pmt(report))
        return n


class _Sink(gr.sync_block):
    """Sends bursts at the time of their tx_time tag."""

    def __init__(self, device, clock, length_tag, lead_time, delay, freq):
        gr.sync_block.__init__(self, "soapy_radio_sink", [np.complex64], None)
        self.device, self.clock, self.length_tag = device, clock, pmt.intern(length_tag)
        self.lead_time, self.delay = round(lead_time * SECOND), clock.duration(delay)
        self.stream = device.setupStream(TX, "CF32", [0])
        self.freq = freq  # of bursts without a tx_freq tag
        self.offset = 0  # present difference from it
        # A digital mixer behind the input. The LimeSDR has one.
        self.has_mixer = "BB" in device.listFrequencies(TX, 0)

    def start(self):
        self.left = 0  # samples of the burst that are still to come
        self.start_time, self.n_sent = None, 0  # start_time is None while a burst is left out
        self.end_time = 0  # of the last burst
        self.end_host_time = 0  # the same in the time of the computer, in s
        self.pending, self.finished = [], []  # reports
        self.device.activateStream(self.stream)
        return True

    def stop(self):
        if self.left and self.start_time is not None and self.n_sent:
            # The driver keeps a part of a packet until its end comes, and would send it with the next burst.
            self._write(np.zeros(1, np.complex64), True)
        time.sleep(min(max(self.end_host_time - time.monotonic(), 0), 5))  # what has been handed over is sent
        self.device.deactivateStream(self.stream)
        return True

    def _write(self, samples, end):
        """Hand over a part of the burst. Every part gets its time, or the driver would send it immediately."""
        time_ns = self.start_time + self.clock.duration(self.n_sent)
        result = self.device.writeStream(self.stream, [samples], len(samples), HAS_TIME | (END_BURST if end else 0), time_ns, 100000)
        n = max(result.ret, 0)
        self.n_sent += n
        return n

    def set_freq(self, freq):
        self.device.setFrequency(TX, 0, freq)
        if self.has_mixer:
            self.device.setFrequency(TX, 0, "BB", 0)
        self.freq, self.offset = freq, 0

    def _tune(self, freq):
        """Set the frequency for the next burst. False if the radio can't do it."""
        offset = freq - self.freq
        if offset == self.offset:
            return True
        while self.clock.now() < self.end_time + self.delay and time.monotonic() < self.end_host_time + 1:
            time.sleep(0.001)  # the burst before is still being sent
        try:
            if not self.has_mixer:
                self.device.setFrequency(TX, 0, freq)
            # The driver of the LimeSDR doesn't report a frequency that is out of range.
            elif any(r.minimum() <= offset <= r.maximum() for r in self.device.getFrequencyRange(TX, 0, "BB")):
                # Only this doesn't disturb the receiver. When both directions get the same frequency, the LimeSDR switches the
                # receiver to the oscillator of the transmitter, and back when they differ again.
                self.device.setFrequency(TX, 0, "BB", offset)
            else:
                return False
        except RuntimeError:
            return False
        self.offset = offset
        return True

    def _begin(self, position):
        """Decide when the burst is sent, or if it is left out"""
        tags = {pmt.symbol_to_string(tag.key): tag.value for tag in self.get_tags_in_range(0, position, position + 1)}
        self.left = pmt.to_long(tags[pmt.symbol_to_string(self.length_tag)])
        deadline = time.monotonic() + 5
        while self.clock.sample_time is None and time.monotonic() < deadline:
            time.sleep(0.01)  # nothing received yet, so the time isn't known
        tuned = self.clock.sample_time is not None and self._tune(pmt.to_double(tags["tx_freq"]) if "tx_freq" in tags else self.freq)
        if self.clock.sample_time is None:  # or not any more, when the flowgraph has been stopped in the meantime
            self.start_time = None
            self.logger.warn("burst left out: the radio receives nothing")
            return
        now, wanted = self.clock.now(), None
        if "tx_time" in tags:
            wanted = pmt.to_uint64(pmt.tuple_ref(tags["tx_time"], 0)) * SECOND + round(pmt.to_double(pmt.tuple_ref(tags["tx_time"], 1)) * SECOND)
            wanted -= self.delay
        start, odd = self.clock.grid(max(now + 2 * self.lead_time, self.end_time) if wanted is None else wanted)
        result = "frequency" if not tuned else "late" if start < now + self.lead_time else "overlap" if start < self.end_time else "sent"
        tx_time = start + self.delay
        report = {"result": result, "tx_time": (tx_time // SECOND, tx_time % SECOND / SECOND), "lead_time": (start - now) / SECOND}
        self.start_time, self.n_sent = start if result == "sent" else None, 0
        if result == "sent":
            self.last_end_time, self.end_time = self.end_time, start + self.clock.duration(self.left)
            self.end_host_time = time.monotonic() + (self.end_time - now) / SECOND + 0.02
            self.report = report
            # The LimeSDR handles samples in pairs. A burst that starts between two of them would be sent one sample later.
            before = start - self.clock.duration(1)
            if odd and before >= self.last_end_time:
                self.start_time = before
                for _ in range(10):  # each one waits up to 0.1 s
                    if self._write(np.zeros(1, np.complex64), False):
                        break
        else:
            self.finished.append(report)
            self.logger.warn(f"burst left out: {result}, lead time {report['lead_time'] * 1e3:.1f} ms")

    def work(self, input_items, output_items):
        samples = input_items[0]
        if not self.left:
            position = self.nitems_read(0)
            tags = self.get_tags_in_window(0, 0, len(samples), self.length_tag)
            start = min((tag.offset for tag in tags), default=position + len(samples))
            if start > position:
                return start - position  # not part of a burst
            self._begin(position)
        n = min(self.left, len(samples))
        if self.start_time is not None:
            n = self._write(samples[:n], n == self.left)
        self.left -= n
        if not self.left and self.start_time is not None:
            self.pending.append((max(self.end_time, self.clock.now()), self.report))
        return n

    def reports(self):
        """Dictionaries for bursts that are finished. If a packet came too late, the radio has thrown it away."""
        reports = [self.finished.pop(0) for _ in range(len(self.finished))]
        # Some 10 ms later, all messages of the radio have arrived.
        if self.pending and self.clock.now() > self.pending[0][0] + SECOND // 50:
            _, report = self.pending.pop(0)
            if self.device.readStreamStatus(self.stream, timeoutUs=0).ret == TIME_ERROR:
                report["result"] = "late"
                self.logger.warn("the radio got a part of a burst too late")
            reports.append(report)
        return reports


class lora_sdr_soapy_radio(gr.hier_block2):
    """Radio with SoapySDR driver, whose received samples have the right time, and that sends at a given time

    The Soapy source of GNU Radio sets the rx_time tag only at the start and after an overflow. Not every driver reports an
    overflow: with the LimeSDR, the time is wrong after lost samples. This block looks at the time of each packet, and sets
    the tag again after each gap. The Soapy sink of GNU Radio can't send at a given time.

    Receiving and sending have the same clock. For an answer 1 s after a frame, take its end_time and add 1 s for tx_time.

    Args:
        device_args: which radio, e.g. "driver=lime"
        samp_rate: samples per second for both directions
        rx_freq, tx_freq: in Hz
        rx_gain, tx_gain: in dB. Keep rx_gain constant to compare the power of frames.
        rx_antenna, tx_antenna: names that the driver knows. Its default if empty.
        rx_bandwidth, tx_bandwidth: of the analog filters in Hz. The default of the driver if 0.
        transmit: with an input for bursts. Otherwise the transmitter of the radio isn't touched.
        length_tag: name of the tag that starts a burst and tells its number of samples. frame_len comes from lora_tx.
        lead_time: a burst is left out if its first samples come less than this time before it has to start, in seconds. Measured
            with a LimeSDR Mini 2: 5 ms are enough from 1 MS/s on, 8 ms at 0.5 MS/s.
        round_trip_delay: samples from tx_time to the time when the radio itself receives the signal. Bursts start earlier by that,
            so that times of received and sent signals fit together. If None, 96 for the LimeSDR Mini (measured with 0.5 to
            4 MS/s), and otherwise 0.
        packet_size: samples per read. 0 is the right value for the LimeSDR, and otherwise the one that the driver suggests.
        device: an opened SoapySDR.Device to use instead of device_args

    Input (only with transmit): bursts. The first sample has the length tag, and a tag tx_time with a value like that of rx_time.
        Without tx_time, the burst is sent as soon as possible. A tag tx_freq gives the frequency of the burst in Hz, instead of the
        parameter tx_freq. The radio is only tuned between two bursts, which usually takes 3 to 5 ms with a LimeSDR Mini 2, so
        leave at least 20 ms between them. For the LimeSDR, tx_bandwidth has to cover twice the largest distance from the parameter
        tx_freq. Samples in between are left out. The amplitude is 1 at most.
    Output: received samples
    Message ports:
        tx_status: a dictionary for each burst: result is "sent", "late", "overlap", when it would start before the end
            of the one before it, or "frequency", when the radio can't send there. Also tx_time and lead_time, how long before
            tx_time the first samples came. Those of bursts that are left out come first, so tell them apart by tx_time.
    """

    def __init__(self, device_args="driver=lime", samp_rate=1000000, rx_freq=868100000, rx_gain=40, rx_antenna="", rx_bandwidth=0,
                 transmit=False, tx_freq=868100000, tx_gain=0, tx_antenna="", tx_bandwidth=0, length_tag="frame_len", lead_time=0.005,
                 round_trip_delay=None, packet_size=0, device=None):
        gr.hier_block2.__init__(self, "lora_sdr_soapy_radio", gr.io_signature(int(transmit), int(transmit), gr.sizeof_gr_complex),
                                gr.io_signature(1, 1, gr.sizeof_gr_complex))
        self.message_port_register_hier_out("tx_status")
        if device is None:
            import SoapySDR
            device = SoapySDR.Device(device_args)
        self.device = device
        if not device.hasHardwareTime():
            raise RuntimeError("this radio doesn't tell the time of its samples")
        settings = [(RX, rx_antenna, rx_bandwidth, rx_freq, rx_gain)]
        if transmit:
            settings.append((TX, tx_antenna, tx_bandwidth, tx_freq, tx_gain))
        for direction, *_ in settings:
            device.setSampleRate(direction, 0, samp_rate)
        for direction, antenna, bandwidth, freq, gain in settings:
            if antenna:
                device.setAntenna(direction, 0, antenna)
            if bandwidth:
                device.setBandwidth(direction, 0, bandwidth)
            device.setFrequency(direction, 0, freq)
            device.setGain(direction, 0, gain)
        self.sink = None
        clock = _Clock(device)
        if not packet_size and device.getHardwareKey().startswith("LimeSDR"):
            packet_size = 1020
        self.source = _Source(device, clock, packet_size)
        self.connect(self.source, self)
        self.msg_connect((self.source, "tx_status"), (self, "tx_status"))
        if transmit:
            if round_trip_delay is None:
                round_trip_delay = 96 if device.getHardwareKey().startswith("LimeSDR-Mini") else 0
            self.source.sink = self.sink = _Sink(device, clock, length_tag, lead_time, round_trip_delay, tx_freq)
            self.connect(self, self.sink)

    def close(self):
        """After the flowgraph has ended, to use the device for another radio block. This one can't be started again."""
        for block in (self.source, self.sink):
            if block:
                self.device.closeStream(block.stream)

    def set_rx_freq(self, rx_freq):
        self.device.setFrequency(RX, 0, rx_freq)

    def set_rx_gain(self, rx_gain):
        self.device.setGain(RX, 0, rx_gain)

    def set_tx_freq(self, tx_freq):
        self.sink.set_freq(tx_freq)

    def set_tx_gain(self, tx_gain):
        self.device.setGain(TX, 0, tx_gain)
