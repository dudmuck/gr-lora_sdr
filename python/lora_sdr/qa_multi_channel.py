#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Reception of several channels at the same time."""

import time

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest
from gnuradio.fft import window
from gnuradio.filter import firdes

from qa_frame_tx import Messages, lora_sdr, make_pdu
from qa_reception_info import time_tag

CENTER = 903e6
RATE = 2000000
# The first eight channels of LoRaWAN in the USA, and the wide one over the middle of them
CHANNELS = [(902.3e6 + 200e3 * i, 125000, (7, 8, 9, 10)) for i in range(8)] + [(903e6, 500000, (8,))]


def make_frames(settings, rate, **kind):
    """Samples of each frame (payload, sf, bw) with an amplitude of 1, from the start of the preamble to the end of the last symbol.
    kind: more parameters of frame_tx"""
    messages = [make_pdu(payload, sf=sf, bw=bw) for payload, sf, bw in settings]
    tb, source, transmitter, sink = gr.top_block(), Messages(messages), lora_sdr.frame_tx(samp_rate=rate, **kind), blocks.vector_sink_c()
    tb.msg_connect((source, "out"), (transmitter, "in"))
    tb.connect(transmitter, sink)
    tb.start()
    n, deadline = -1, time.monotonic() + 20
    while time.monotonic() < deadline and (len(sink.tags()) < len(settings) or n != sink.nitems_read(0)):
        n = sink.nitems_read(0)
        time.sleep(0.05)
    tb.stop()
    tb.wait()
    samples = np.array(sink.data(), np.complex64)
    frames = [samples[tag.offset:tag.offset + pmt.to_python(tag.value)] for tag in sorted(sink.tags(), key=lambda tag: tag.offset)]
    return [frame / np.sqrt(np.mean(np.abs(frame) ** 2)) for frame in frames]


class qa_multi_channel(gr_unittest.TestCase):

    def _signal(self, frames, noise, rate=RATE, center=CENTER, seed=1):
        """Frames (payload, start, frequency, sf, bw, amplitude) in noise of the given power per 125 kHz, and their ends"""
        rng, ends, parts = np.random.default_rng(seed), [], []
        all_samples = make_frames([(payload, sf, bw) for payload, _, _, sf, bw, _ in frames], rate)
        for samples, (_, start, freq, _, _, amplitude) in zip(all_samples, frames):
            shift = np.exp(2j * np.pi * ((freq - center) / rate * np.arange(len(samples)) % 1))
            parts.append((start, amplitude * samples * shift))
            ends.append(start + len(samples))
        n = max(ends) + rate // 200  # what the last frame needs behind it
        signal = np.sqrt(noise * rate / 125000 / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
        for start, samples in parts:
            signal[start:start + len(samples)] += samples
        return signal.astype(np.complex64), ends

    def _receive(self, signal, channels=CHANNELS, rate=RATE, center=CENTER, tags=(), **kwargs):
        """[(payload, dictionary)] of all PDUs with a valid CRC"""
        source, pdus = blocks.vector_source_c(signal, False, 1, tags), blocks.message_debug()
        rx = lora_sdr.lora_sdr_lora_rx_multi_channel(rate, center, channels, print_rx=False, soft_decoding=True, **kwargs)
        tb = gr.top_block()
        tb.connect(source, rx)
        tb.msg_connect((rx, "pdu"), (pdus, "store"))
        tb.run()
        pdus = [pdus.get_message(i) for i in range(pdus.num_messages())]
        pdus = [(bytes(pmt.u8vector_elements(pmt.cdr(pdu))), pmt.to_python(pmt.car(pdu))) for pdu in pdus]
        return [pdu for pdu in pdus if pdu[1]["crc_valid"]]

    def test_001_one_channel_out_of_the_signal(self):
        """channel_selector gives the same samples as a mixer in front of the filter, and exact times."""
        offset, decimation, n, rng = -431234.5, 8, 40000, np.random.default_rng(1)
        taps = firdes.low_pass(1, RATE, 125e3, 62.5e3, window.WIN_BLACKMAN)
        delay = len(taps) // 2
        signal = (rng.standard_normal(n) + 1j * rng.standard_normal(n)).astype(np.complex64)
        other = gr.tag_t()
        other.offset, other.key, other.value = 50, pmt.intern("new_frame"), pmt.PMT_T
        positions = {0: (5, 0.9999995), 20003: (9, 0.25), 20004: (9, 0.5), 30000: (11, 0.0)}
        tags = [time_tag(position, *time) for position, time in positions.items()] + [other]
        tb, source, sink = gr.top_block(), blocks.vector_source_c(signal, False, 1, tags), blocks.vector_sink_c()
        tb.connect(source, lora_sdr.channel_selector(RATE, offset, decimation, taps), sink)
        tb.run()
        mixed = signal * np.exp(-2j * np.pi * (offset / RATE * np.arange(n) % 1))
        np.testing.assert_allclose(sink.data(), np.convolve(mixed, taps)[:n:decimation], atol=1e-3)
        self.assertEqual([pmt.symbol_to_string(tag.key) for tag in sink.tags()], ["rx_time"] * len(positions))
        for tag, (position, (seconds, fraction)) in zip(sorted(sink.tags(), key=lambda tag: tag.offset), positions.items()):
            late = tag.offset * decimation - delay - position
            self.assertIn(late, range(decimation))
            whole, rest = pmt.to_python(tag.value)
            self.assertTrue(0 <= rest < 1)
            self.assertAlmostEqual(whole + rest, seconds + fraction + late / RATE, delta=1e-9)

        for arguments in (0, 0, 8, taps), (RATE, 0, 0, taps), (RATE, 0, 8, [1, 1]), (RATE, 0, 8, []):
            self.assertRaises(ValueError, lora_sdr.channel_selector, *arguments)

    def test_002_all_channels_at_the_same_time(self):
        """One frame for each spreading factor in each channel, nearly all of them at the same time. Each one comes once, with
        its channel, SNR and power."""
        rng, frames = np.random.default_rng(2), []
        for freq, bw, sfs in CHANNELS:
            for sf in sfs:
                frames.append((rng.bytes(12), int(rng.integers(20000, 60000)), freq, sf, bw, 0.1))
        signal, ends = self._signal(frames, noise=0.001)
        received = self._receive(signal)
        self.assertEqual(sorted(payload for payload, _ in received), sorted(frame[0] for frame in frames))
        for payload, info in received:
            i = [frame[0] for frame in frames].index(payload)
            _, _, freq, sf, bw, _ = frames[i]
            with self.subTest(freq=freq, sf=sf):
                self.assertEqual((info["center_freq"], info["bw"], info["sf"]), (freq, bw, sf))
                self.assertEqual(CHANNELS[info["channel"]][0:2], (freq, bw))
                self.assertAlmostEqual(info["power"], -20, delta=1.5)
                self.assertAlmostEqual(info["end_sample"], ends[i], delta=0.25 * RATE / bw)
                self.assertNotIn("end_time", info)

    def test_003_time_of_a_frame(self):
        """End of a frame in the input and in the time of the radio, for different rates, bandwidths and frequencies, also after
        lost samples"""
        for rate, center, channels in (
                (2000000, 903e6, [(902.3e6, 125000, (7,)), (902.5e6, 125000, (7,)), (903e6, 500000, (8,)), (903.71234e6, 250000, (8,))]),
                (1875000, 868.4e6, [(868.1e6, 125000, (7,)), (868.95e6, 125000, (5,))]),
                (1000000, 915e6, [(915e6, 500000, (7,)), (915.4e6, 125000, (7,))])):
            rng, frames, start = np.random.default_rng(3), [], 20000
            for _ in range(3):
                for freq, bw, (sf,) in channels:
                    frames.append((rng.bytes(8), start + int(rng.integers(1000)), freq, sf, bw, 1))
                    start += rate // 20
            signal, ends = self._signal(frames, noise=0.01, rate=rate, center=center)
            gap = frames[len(channels)][1] - 5003
            tags = [time_tag(3, 1700000000, 0.9999), time_tag(gap, 1700000007, 0.123456)]
            received = {payload: info for payload, info in self._receive(signal, channels, rate, center, tags)}
            for i, (payload, _, freq, sf, bw, _) in enumerate(frames):
                with self.subTest(rate=rate, freq=freq, bw=bw, i=i):
                    info = received[payload]
                    self.assertEqual(info["center_freq"], int(freq))
                    self.assertAlmostEqual(info["end_sample"], ends[i], delta=0.15 * rate / bw)
                    seconds, fraction = info["end_time"]
                    expected = 0.9999 + (ends[i] - 3) / rate if ends[i] < gap else 7.123456 + (ends[i] - gap) / rate
                    self.assertAlmostEqual(seconds - 1700000000 + fraction, expected, delta=0.15 / bw)

    def test_004_strong_frame_in_the_next_channel(self):
        """A frame is received during one that is 55 dB stronger 200 kHz beside it, and the strong one comes only once."""
        rng, frames = np.random.default_rng(4), []
        for i, (sf, other_sf) in enumerate(((7, 7), (7, 10), (10, 7), (8, 9))):
            start = 20000 + i * RATE // 2
            frames += [(rng.bytes(10), start + 9000, 902.9e6, sf, 125000, 10 ** (-55 / 20)), (rng.bytes(60), start, 903.1e6, other_sf, 125000, 1)]
        signal, _ = self._signal(frames, noise=10 ** (-65 / 10))
        received = self._receive(signal, CHANNELS[:8])
        self.assertEqual(sorted((payload, info["center_freq"]) for payload, info in received), sorted((frame[0], int(frame[2])) for frame in frames))

    def test_005_carrier_beside_the_middle(self):
        """A carrier 25 kHz beside the middle of the channel: 28 ppm at 903 MHz, more than LoRaWAN devices may have"""
        rng, frames = np.random.default_rng(5), []
        for i, (carrier, sf, channel) in enumerate((carrier, sf, channel) for carrier in (-25e3, 25e3) for sf, channel in ((7, 0), (8, 6), (8, 8))):
            freq, bw, _ = CHANNELS[channel]
            frames.append((rng.bytes(10), 20000 + i * RATE // 8, freq + carrier, sf, bw, 1))
        signal, _ = self._signal(frames, noise=0.1)
        received = self._receive(signal)
        self.assertEqual([payload for payload, _ in sorted(received, key=lambda pdu: pdu[1]["end_sample"])], [frame[0] for frame in frames])

    def test_006_parameters(self):
        for rate, channels in ((RATE, []), (RATE, [(904.1e6, 125000, (7,))]), (RATE, [(903e6, 300000, (7,))]), (125000, [(903e6, 125000, (7,))]),
                               (RATE, [(903e6, 125000, (4,))]), (RATE, [(903e6, 125000, ())])):
            with self.subTest(rate=rate, channels=channels):
                self.assertRaises(ValueError, lora_sdr.lora_sdr_lora_rx_multi_channel, rate, CENTER, channels)


if __name__ == "__main__":
    gr_unittest.run(qa_multi_channel)
