#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""The channel filter of the receiver: a fixed one to find a frame, and then one around its carrier."""

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest
from gnuradio.fft import window
from gnuradio.filter import firdes

from qa_frame_sync import BW, OS, STEPS, FrameSyncTestCase, lora_sdr

CENTER_FREQ = 915000000


def fixed_filter(samples):
    """The first filter alone"""
    return np.convolve(samples, firdes.low_pass(1, OS * BW, 0.5 * BW, 0.2 * BW, window.WIN_BLACKMAN))[:len(samples)]


def transmit(frame, start, carrier, invert_iq=False):
    """A frame as the receiver gets it, when the crystal of the transmitter moves the carrier by a part of the bandwidth.
    The clock of the chips comes from the same crystal. start is the time of the first sample in the frame."""
    times = start + np.arange((len(frame) - STEPS) // STEPS - 10) * STEPS * (1 + carrier * BW / CENTER_FREQ)
    samples = np.interp(times, np.arange(len(frame)), frame)
    return (samples.conj() if invert_iq else samples) * np.exp(2j * np.pi * carrier / OS * np.arange(len(samples)))


class qa_channel_filter(FrameSyncTestCase):

    def test_001_symbols_beside_the_channel(self):
        """All the power of a symbol stays in one bin, also when the carrier is off and with inverted IQ."""
        for sf in 6, 8:
            n = 1 << sf
            chips = np.arange(n)
            downchirp = np.exp(-2j * np.pi * (chips ** 2 / (2 * n) - chips / 2))
            frame = self._frame("LoRa! " * 5, sf)
            for invert_iq in False, True:
                with self.subTest(sf=sf, invert_iq=invert_iq):
                    frames = [np.zeros(20 * OS * n)]
                    for i, carrier in enumerate((-0.2, -0.1, 0, 0.1, 0.2) * 2):
                        frames += [transmit(frame, 3 * i, round(carrier * n) / n, invert_iq), np.zeros(20 * OS * n)]
                    samples = np.concatenate(frames)
                    share = []
                    for received, channel_filter in (samples, True), (fixed_filter(samples), False):
                        _, headers, _ = self._receive([received], sf, snr=50, center_freq=CENTER_FREQ, invert_iq=invert_iq,
                                                      channel_filter=channel_filter)
                        self.assertEqual(len(headers), 10)
                        power = np.abs(np.fft.fft(self.symbols.reshape(-1, n) * downchirp)) ** 2
                        share.append((power.max(axis=1) / power.sum(axis=1)).min())
                    self.assertGreater(share[0], 0.92)
                    self.assertLess(share[1], 0.85)

    def test_002_weak_frames_beside_the_channel(self):
        """With the first filter alone, a part of the signal is missing."""
        payload, n_frames = b"LoRa! " * 3, 200
        for sf, snr, minimum in (6, -13, 173), (7, -16, 170), (9, -21.5, 156):
            n, rng = OS << sf, np.random.default_rng(sf)
            frame = self._frame(payload.decode(), sf)
            frames = [np.zeros(20 * n)]
            for _ in range(n_frames):
                frames += [transmit(frame, rng.integers(STEPS), rng.choice((-1, 1)) * rng.uniform(0.1, 0.2)),
                           np.zeros(10 * n + rng.integers(n))]
            samples = np.concatenate(frames)
            noise = rng.standard_normal(len(samples)) + 1j * rng.standard_normal(len(samples))
            samples = samples + noise * np.sqrt(0.5 * 10 ** (-snr / 10))
            n_right = []
            for received, channel_filter in (samples, True), (fixed_filter(samples), False):
                data, _, _ = self._receive([received], sf, center_freq=CENTER_FREQ, soft_decoding=True, channel_filter=channel_filter)
                n_right.append(data.count(payload))
            with self.subTest(sf=sf):
                self.assertGreaterEqual(n_right[0], minimum)
                self.assertGreaterEqual(n_right[0], n_right[1] + 6)

    def test_003_signal_in_the_next_channel(self):
        """A stronger frame beside the channel."""
        sf, payload = 7, b"LoRa!"
        frame = self._frame(payload.decode(), sf)[::STEPS]
        frames = [np.zeros(20 * OS << sf)]
        for i in range(10):
            other = np.roll(frame, 50 * i) * np.exp(2j * np.pi * (-1) ** i * 1.5 / OS * np.arange(len(frame)))
            frames += [frame + 30 * other, np.zeros(20 * OS << sf)]
        for channel_filter in True, False:
            with self.subTest(channel_filter=channel_filter):
                data, _, _ = self._receive(frames, sf, snr=20, center_freq=CENTER_FREQ, channel_filter=channel_filter)
                self.assertEqual(data.count(payload), 10 if channel_filter else 0)

    def test_004_long_symbols_with_the_default_buffer(self):
        """The block in front of the receiver doesn't need a buffer for a whole symbol."""
        sf, payload = 12, b"LoRa!"
        frame = self._frame(payload.decode(), sf)[::STEPS]
        data, _, _ = self._receive([np.zeros(5 * OS << sf), frame, np.zeros(5 * OS << sf)], sf, snr=0, center_freq=CENTER_FREQ,
                                   channel_filter=True)
        self.assertEqual(data, payload)

    def test_005_spreading_factor_from_a_tag(self):
        payload = b"LoRa!"
        frames, tags, n = [], [], 0
        for sf in 7, 12, 5, 9:
            tag = gr.tag_t()
            tag.offset, tag.key = n, pmt.intern("new_frame")
            tag.value = pmt.dict_add(pmt.make_dict(), pmt.intern("sf"), pmt.from_long(sf))
            tags.append(tag)
            frames += [np.zeros(3 * OS << sf), self._frame(payload.decode(), sf)[::STEPS], np.zeros(3 * OS << sf)]
            n = sum(map(len, frames))
        frames.append(np.zeros(10 * OS << 9))
        data, headers, _ = self._receive(frames, 7, snr=20, tags=tags, center_freq=CENTER_FREQ, channel_filter=True)
        self.assertEqual([header["sf"] for header in headers], [7, 12, 5, 9])
        self.assertEqual(data, 4 * payload)

    def test_006_same_symbols_with_any_input_buffer(self):
        sf = 5
        frame = self._frame("LoRa! " * 5, sf)
        frames = [np.zeros(20 * OS << sf)]
        for i in range(10):
            frames += [transmit(frame, 3 * i, 0.02 * i - 0.1), np.zeros((20 * OS << sf) + 7 * i)]
        symbols = []
        for input_buffer in 512, None:
            data, _, _ = self._receive(frames, sf, snr=10, input_buffer=input_buffer, center_freq=CENTER_FREQ, channel_filter=True)
            self.assertEqual(data, 10 * b"LoRa! " * 5)
            symbols.append(self.symbols)
        np.testing.assert_allclose(*symbols, atol=1e-4)

    def test_007_no_filter_without_oversampling(self):
        rx = lora_sdr.lora_sdr_lora_rx(bw=BW, samp_rate=BW, channel_filter=True)
        self.assertFalse(hasattr(rx, "channel_filter_0"))

    def _filter(self, samples, taps, n_outputs, tags=(), policy=None, **kwargs):
        """The outputs of the block channel_filter, and their tags"""
        tb = gr.top_block()
        block = lora_sdr.channel_filter(taps, **kwargs)
        if policy is not None:
            block.set_tag_propagation_policy(policy)
        sinks = [blocks.vector_sink_c() for _ in range(n_outputs)]
        tb.connect(blocks.vector_source_c(samples, False, 1, tags), block)
        for port, sink in enumerate(sinks):
            tb.connect((block, port), sink)
        tb.run()
        return [np.array(sink.data()) for sink in sinks], [sink.tags() for sink in sinks]

    def test_008_same_delay_of_both_signals(self):
        rng = np.random.default_rng(1)
        samples = (rng.standard_normal(50000) + 1j * rng.standard_normal(50000)).astype(np.complex64)
        for transition in 0.05, 0.2, 1:
            taps = firdes.low_pass(1, OS, 0.5, transition)
            for n_outputs in 1, 2:
                with self.subTest(n_taps=len(taps), n_outputs=n_outputs):
                    outputs, _ = self._filter(samples, taps, n_outputs)
                    n = len(outputs[0])
                    self.assertGreater(n, 49000)
                    np.testing.assert_allclose(outputs[0], np.convolve(samples, taps)[:n], atol=1e-5)
                    if n_outputs == 2:
                        np.testing.assert_array_equal(outputs[1], np.concatenate((np.zeros(len(taps) // 2), samples))[:n])

    def test_009_tags_move_with_the_signal(self):
        taps = firdes.low_pass(1, OS, 0.5, 0.2)
        offsets = [0, 1, 8000, 20001]
        tags = []
        for offset in offsets:
            tag = gr.tag_t()
            tag.offset, tag.key, tag.value = offset, pmt.intern("new_frame"), pmt.from_long(offset)
            tags.append(tag)
        _, received = self._filter(np.zeros(30000), taps, 2, tags)
        self.assertEqual([(tag.offset - len(taps) // 2, pmt.to_long(tag.value)) for tag in received[0]], list(zip(offsets, offsets)))
        self.assertEqual(len(received[1]), 0)
        _, received = self._filter(np.zeros(30000), taps, 2, tags, gr.TPP_DONT)
        self.assertEqual([len(tags) for tags in received], [0, 0])
        tags[2].key = pmt.intern("rx_time")
        _, received = self._filter(np.zeros(30000), taps, 2, tags, pass_tags=False)
        self.assertEqual([(tag.offset - len(taps) // 2, str(tag.key)) for tag in received[0]], [(8000, "rx_time")])
        self.assertEqual(len(received[1]), 0)

    def test_010_even_number_of_taps(self):
        with self.assertRaises(ValueError):
            lora_sdr.channel_filter([0.25] * 4)

    def test_011_preambles_beside_the_channel(self):
        """The fixed filter takes a part of the preamble. The end of a weak one is found with a filter around its carrier."""
        payload, n_frames = b"LoRa! " * 3, 200
        for sf, snr, invert_iq in (6, -13, False), (7, -16, True), (9, -21.5, False):
            n, rng = OS << sf, np.random.default_rng(1)
            frame = self._frame(payload.decode(), sf)
            frames = [np.zeros(20 * n)]
            for _ in range(n_frames):
                carrier = rng.choice((-1, 1)) * rng.uniform(0.2, 0.25)
                frames += [transmit(frame, rng.integers(STEPS), carrier, invert_iq), np.zeros(10 * n + rng.integers(n))]
            n_right = []
            for carrier_search in True, False:
                data, _, _ = self._receive(frames, sf, snr=snr, center_freq=CENTER_FREQ, soft_decoding=True, invert_iq=invert_iq,
                                           channel_filter=True, carrier_search=carrier_search)
                n_right.append(data.count(payload))
            with self.subTest(sf=sf, invert_iq=invert_iq):
                self.assertGreaterEqual(n_right[0], n_right[1] + 12)

    def test_012_long_preambles_beside_the_channel(self):
        """The samples of the end are stored, also long after the first detection and however many samples come at once."""
        sf, payload = 6, b"LoRa! " * 3
        n, rng = OS << sf, np.random.default_rng(1)
        frame = self._frame(payload.decode(), sf)
        frame = np.concatenate((np.tile(frame[:n * STEPS], 30), frame))
        frames = [np.zeros(20 * n)]
        for _ in range(150):
            frames += [transmit(frame, rng.integers(STEPS), rng.choice((-1, 1)) * 0.22), np.zeros(10 * n + rng.integers(n))]
        n_right, symbols = [], []
        for carrier_search, input_buffer in (False, None), (True, 512), (True, 3000), (True, None):
            data, _, _ = self._receive(frames, sf, snr=-13, input_buffer=input_buffer, center_freq=CENTER_FREQ,
                                       soft_decoding=True, channel_filter=True, carrier_search=carrier_search)
            n_right.append(data.count(payload))
            symbols.append(self.symbols)
        self.assertGreaterEqual(n_right[1], n_right[0] + 12)
        for other in symbols[2:]:
            np.testing.assert_allclose(other, symbols[1], atol=1e-3)

    def test_013_carrier_search_without_a_second_input(self):
        """The switch has no effect then."""
        sf, payload = 7, b"LoRa!"
        frame = self._frame(payload.decode(), sf)[::STEPS]
        symbols = []
        for carrier_search in True, False:
            data, _, _ = self._receive(20 * [np.zeros(5 * OS << sf), frame] + [np.zeros(10 * OS << sf)], sf, snr=-8,
                                       center_freq=CENTER_FREQ, soft_decoding=True, carrier_search=carrier_search)
            self.assertGreaterEqual(data.count(payload), 17)
            symbols.append(self.symbols)
        np.testing.assert_array_equal(*symbols)

    def test_014_same_spreading_factor_in_the_next_channel(self):
        """The filter lets a part of its chirps through, more with the search beside the channel. They aren't the end of a
        preamble. Its frames begin at about the same time."""
        payload, n_frames = b"LoRa! " * 3, 100
        for sf, amplitude, minimum in (6, 60, 176), (7, 100, 189):
            n = OS << sf
            frame = self._frame(payload.decode(), sf)
            frame = frame[:np.flatnonzero(frame)[-1] + 12 * STEPS]
            n_right = 0
            for side in -1.2, 1.2:  # in bandwidths
                rng = np.random.default_rng(sf)
                samples = np.zeros((n_frames, len(frame) // STEPS + 30 * n), complex)
                for row in samples:
                    for start, scale, carrier in (8 * n, amplitude, side), (rng.integers(4 * n, 20 * n), 1, 0):
                        sent = transmit(frame, rng.integers(STEPS), carrier + rng.uniform(-0.05, 0.05))
                        row[start:start + len(sent)] += scale * sent
                data, _, _ = self._receive(samples, sf, snr=20, center_freq=CENTER_FREQ, soft_decoding=True, channel_filter=True)
                n_right += data.count(payload)
            with self.subTest(sf=sf):
                self.assertGreaterEqual(n_right, minimum)

    def _receive_with_stronger(self, sf, other_sf, amplitude, side, gaps):
        """Number of right frames out of 100 at different times during stronger ones with another payload, which follow each
        other after gaps between the two numbers of samples, and number of all frames with a header. side is the distance of
        the stronger ones in bandwidths."""
        payload, n = b"LoRa! " * 3, OS << sf
        frame, other = self._frame(payload.decode(), sf), self._frame("next", other_sf)
        frame, other = (f[:np.flatnonzero(f)[-1] + 12 * STEPS] for f in (frame, other))
        rng = np.random.default_rng(sf)
        samples = np.zeros((100, len(frame) // STEPS + 90 * n), complex)
        for row in samples:
            start = rng.integers(2 * n, 3 * n)
            while start < len(row) - len(other) // STEPS - n:
                sent = transmit(other, rng.integers(STEPS), side + rng.uniform(-0.03, 0.03))
                row[start:start + len(sent)] += amplitude * sent
                start += len(sent) + rng.integers(*gaps)
            sent = transmit(frame, rng.integers(STEPS), rng.uniform(-0.05, 0.05))
            start = rng.integers(50 * n, 70 * n)
            row[start:start + len(sent)] += sent
        data, headers, _ = self._receive(samples, sf, snr=20, center_freq=CENTER_FREQ, soft_decoding=True, channel_filter=True)
        return data.count(payload), len(headers)

    def test_015_pulses_from_the_next_channel(self):
        """A strong signal there sends a short pulse in here at the end of each chirp. With the same spreading factor, they come
        as regularly as the upchirps of a preamble, but they aren't one."""
        sf = 6
        for side in -1.2, 1.2:
            with self.subTest(side=side):
                self.assertGreaterEqual(self._receive_with_stronger(sf, sf, 40, side, (OS << sf, 4 * OS << sf))[0], 97)

    def test_016_pulses_during_a_frame(self):
        """At SF5, such a pulse lasts for a fifth of a symbol and is stronger than the frame. The rest of the symbol is enough."""
        sf = 5
        for side in -1.2, 1.2:
            with self.subTest(side=side):
                self.assertGreaterEqual(self._receive_with_stronger(sf, sf, 40, side, (OS << sf, 4 * OS << sf))[0], 95)

    def test_017_parts_of_stronger_frames(self):
        """In a symbol that is mostly in the gap between two shorter ones, their frames look like pulses. They are just as strong
        as the limit for pulses here, but none of their samples may be left when others are set to zero."""
        n = OS << 8
        self.assertGreaterEqual(self._receive_with_stronger(8, 5, 4, 0, (n // 2, 3 * n // 2))[0], 95)

    def test_018_rest_of_the_next_channel(self):
        """What the fixed filter leaves of a very strong signal there is a chirp in the same place of every symbol. It must be
        weaker than the noise, because it looks like a preamble when it isn't."""
        sf = 7
        for side in -1.2, 1.2:
            with self.subTest(side=side):
                n_right, n_headers = self._receive_with_stronger(sf, sf, 40, side, (OS << sf, 4 * OS << sf))
                self.assertGreaterEqual(n_right, 99)
                self.assertLessEqual(n_headers, 102)


if __name__ == "__main__":
    gr_unittest.run(qa_channel_filter)
