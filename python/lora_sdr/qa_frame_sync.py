#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Detection of frames at any time and carrier frequency offset by frame_sync, and the offsets and SNR it estimates."""

import itertools
import time

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_long_interleaving import LoraTestCase, _Burst, lora_sdr

BW = 812500
OS = 4      # samples per chip at the receiver
STEPS = 8   # time offsets per receiver sample


class FrameSyncTestCase(LoraTestCase):

    def _frame(self, payload, sf, impl_head=False, **kwargs):
        """One frame with OS * STEPS samples per chip."""
        samp_rate = OS * STEPS * BW
        tx = lora_sdr.lora_sdr_lora_tx(bw=BW, cr=1, has_crc=True, impl_head=impl_head, samp_rate=samp_rate, sf=sf,
                                       ldro_mode=0, frame_zero_padd=64, **kwargs)
        tx.lora_sdr_modulate_0.set_min_output_buffer(4 * (OS * STEPS << sf))
        burst, sink = _Burst([payload]), blocks.vector_sink_c()
        tb = gr.top_block()
        tb.msg_connect((burst, "out"), (tx, "in"))
        tb.connect(tx, sink)
        tb.start()
        n, deadline = -1, time.time() + 10
        while time.time() < deadline and (n <= 0 or n != sink.nitems_read(0)):
            n = sink.nitems_read(0)
            time.sleep(0.1)
        tb.stop()
        tb.wait()
        return np.array(sink.data(), np.complex64)

    def _receive(self, frames, sf, snr=None, tags=(), input_buffer=None, impl_head=False, **kwargs):
        """Payload bytes, frame information of the headers and logged values of a receiver for 8 preamble symbols. All
        frames in one flowgraph, as GNU Radio doesn't free the buffers of a receiver and their number is limited. The
        receiver never gets more than input_buffer samples at once."""
        samples = np.concatenate(frames)
        if snr is not None:
            rng = np.random.default_rng(1)
            noise = rng.standard_normal(len(samples)) + 1j * rng.standard_normal(len(samples))
            samples = samples + noise * np.sqrt(0.5 * 10 ** (-snr / 10))
        src = blocks.vector_source_c(samples.astype(np.complex64), False, 1, tags)
        if input_buffer:
            src.set_min_output_buffer(input_buffer)
            src.set_max_output_buffer(input_buffer)
        rx = lora_sdr.lora_sdr_lora_rx(bw=BW, cr=1, has_crc=True, impl_head=impl_head, samp_rate=OS * BW, sf=sf,
                                       ldro_mode=0, print_rx=[False, False], **kwargs)
        sink, symbols, log = blocks.vector_sink_b(), blocks.vector_sink_c(), blocks.vector_sink_f()
        rx.connect(rx.lora_sdr_frame_sync_0, symbols)
        rx.connect((rx.lora_sdr_frame_sync_0, 1), log)
        tb = gr.top_block()
        tb.connect(src, rx, sink)
        tb.run()
        mean_time = rx.lora_sdr_frame_sync_0.pc_work_time_avg()  # only with performance counters
        self.n_calls = round(rx.lora_sdr_frame_sync_0.pc_work_time_total() / mean_time) if mean_time else None
        info = [pmt.to_python(tag.value) for tag in symbols.tags() if pmt.symbol_to_string(tag.key) == "frame_info"]
        self.symbols = np.array(symbols.data(), np.complex64)
        self.frame_info = [pmt.to_python(tag.value) for tag in sink.tags()]
        return bytes(sink.data()), [i for i in info if i["is_header"]], np.array(log.data()).reshape(-1, 5)

    def _receive_copies(self, *args, **kwargs):
        return self._receive_copies_with_log(*args, **kwargs)[0]

    def _receive_copies_with_log(self, sf, n_frames, snr, disturbed=None):
        """Number of right frames out of n_frames at different time and carrier frequency offsets (up to 2 bins), and the
        logged values. disturbed contains the symbols with another signal that is 6 dB stronger, for one frame after the
        other."""
        payload, n = b"LoRa!", OS << sf
        frame, rng = self._frame(payload.decode(), sf), np.random.default_rng(sf)
        frames = [np.zeros(20 * n)]
        for i in range(n_frames):
            samples = frame[rng.integers(STEPS)::STEPS]
            samples = samples * np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(samples)))
            upchirp, downchirp = samples[:n].copy(), samples[10 * n:11 * n].copy()
            for wrong in disturbed[i % len(disturbed)] if disturbed else ():
                other = downchirp if wrong in (10, 11) else upchirp
                samples[wrong * n:(wrong + 1) * n] += 2 * other * np.exp(2j * np.pi * rng.uniform() * np.arange(n) / OS)
            frames += [samples, np.zeros(10 * n + rng.integers(n))]
        data, _, log = self._receive(frames, sf, snr=snr, center_freq=4000000000, soft_decoding=True)
        return data.count(payload), log


class qa_frame_sync(FrameSyncTestCase):

    def _check_offsets(self, invert_iq):
        """The estimate doesn't depend on the time offset. One bin at SF5 and 812.5 kHz is 28 ppm of clock offset at
        915 MHz, which is too much for the end of a long frame."""
        sf, center_freq, payload = 5, 915000000, "LoRa! " * 42
        frame = self._frame(payload, sf)
        pad = np.zeros(20 * OS << sf)
        offsets = range(0, OS * STEPS, 2)
        for cfo in (-0.25, 0, 0.6):  # in bins, before mirroring
            # The sender derives both frequencies from one crystal. Mirroring the spectrum changes the sign of the
            # carrier offset only.
            ppm = cfo * BW / (1 << sf) / center_freq * (-1 if invert_iq else 1)
            t = np.arange(int(len(frame) / STEPS / (1 + ppm)) - 2)
            frames = [pad]
            for offset in offsets:
                samples = np.interp(t * (1 + ppm) * STEPS + offset, np.arange(len(frame)), frame)
                samples = samples * np.exp(2j * np.pi * cfo / (OS << sf) * t)
                frames += [samples.conj() if invert_iq else samples, pad]
            data, info, _ = self._receive(frames, sf, center_freq=center_freq, invert_iq=invert_iq)
            self.assertEqual(len(info), len(offsets))
            for i, offset in enumerate(offsets):
                with self.subTest(cfo=cfo, offset=offset / (OS * STEPS)):
                    self.assertAlmostEqual(info[i]["cfo_int"] + info[i]["cfo_frac"], cfo, delta=0.1)
                    self.assertEqual(data[i * len(payload):(i + 1) * len(payload)].decode(errors="replace"), payload)

    def test_001_carrier_and_time_offsets(self):
        self._check_offsets(False)

    def test_002_carrier_and_time_offsets_inverted_iq(self):
        self._check_offsets(True)

    def test_003_window_in_the_middle_of_a_chirp(self):
        """The receiver starts looking for a preamble at any time. With a window that begins in the middle of a chirp and
        some fractional offsets, the two halves cancel each other in the right bin and are the highest in both next to it."""
        sf, payload = 7, b"LoRa!"
        samples_per_symbol = OS << sf
        frame = self._frame(payload.decode(), sf)
        offsets = range(0, OS * STEPS, 2)
        for cfo in np.arange(-0.5, 0.5, 0.125):  # in bins
            with self.subTest(cfo=cfo):
                frames = [np.zeros(20 * samples_per_symbol + samples_per_symbol // 2)]
                for offset in offsets:
                    samples = frame[offset::STEPS]
                    samples = samples * np.exp(2j * np.pi * cfo / samples_per_symbol * np.arange(len(samples)))
                    # After a frame, the windows are a quarter of a symbol after the start of its preamble symbols.
                    symbols = len(samples) // samples_per_symbol + 20
                    frames += [samples, np.zeros(symbols * samples_per_symbol + 3 * samples_per_symbol // 4 - len(samples))]
                data, _, _ = self._receive(frames, sf, snr=10)
                self.assertEqual(data.count(payload), len(offsets))

    def test_004_snr_with_longer_preamble(self):
        """All the symbols used for the SNR estimate are from the preamble."""
        sf, payload, snr = 7, b"LoRa!", 10
        pad = np.zeros(20 * OS << sf)
        frame = self._frame(payload.decode(), sf)[::STEPS]
        for preamble_len in (8, 10, 12, 14, 16, 20):
            with self.subTest(preamble_len=preamble_len):
                longer = np.concatenate((np.tile(frame[:OS << sf], preamble_len - 8), frame))
                frames = [pad]
                for offset in (0, 30, 60, 90):  # in chips
                    frames += [np.zeros(offset * OS), longer, pad]
                data, _, log = self._receive(frames, sf, snr=snr)
                self.assertEqual(data, payload * 4)
                np.testing.assert_allclose(log[:, 0], snr, atol=1)

    def test_005_first_network_identifier_before_its_window(self):
        """With a negative carrier offset, the first network identifier begins in the window of the last preamble symbol.
        This part has to be used too: here the rest is attenuated. It is also kept when that preamble symbol is read wrong."""
        sf, cfo, payload = 7, -28, b"LoRa!"
        samples_per_symbol = OS << sf
        frame = self._frame(payload.decode(), sf)[::STEPS].copy()
        frame[8 * samples_per_symbol - cfo * OS:9 * samples_per_symbol - cfo * OS] *= 0.2  # the window after it
        other = np.zeros(len(frame), np.complex64)
        other[7 * samples_per_symbol:8 * samples_per_symbol] = 2 * np.roll(frame[:samples_per_symbol], 40 * OS)
        pad = np.zeros(20 * samples_per_symbol)
        for name, samples in ("undisturbed", frame), ("last preamble symbol read wrong", frame + other):
            with self.subTest(name):
                samples = samples * np.exp(2j * np.pi * cfo / samples_per_symbol * np.arange(len(samples)))
                # the highest possible center frequency, as this signal has no clock offset
                data, _, _ = self._receive([pad, samples, pad], sf, center_freq=4000000000)
                self.assertEqual(data, payload)

    def test_006_drifting_carrier(self):
        """A transmitter's carrier can drift at the start of a frame. At some offsets, the last preamble symbols are then two
        bins off, or the two network identifiers are rounded differently and the second one tells the offset of the payload."""
        sf, payload = 7, b"LoRa!"
        samples_per_symbol = OS << sf
        frame = self._frame(payload.decode(), sf)
        offsets = range(0, OS * STEPS, 2)
        drifts = [(-1.5, 10), (1, 5), (-0.8, 3)]  # in bins, and time constants in symbols
        for (drift, time_constant), cfo in itertools.product(drifts, np.arange(0, 1, 0.125)):
            with self.subTest(drift=drift, time_constant=time_constant, cfo=cfo):
                frames = [np.zeros(20 * samples_per_symbol)]
                for i, offset in enumerate(offsets):
                    samples = frame[offset::STEPS]
                    t = np.arange(len(samples)) / samples_per_symbol
                    phase = cfo * t + drift * time_constant * (1 - np.exp(-t / time_constant))
                    frames += [samples * np.exp(2j * np.pi * phase),
                               np.zeros(20 * samples_per_symbol + i * samples_per_symbol // len(offsets))]
                # the highest possible center frequency, as this signal has no clock offset
                data, _, _ = self._receive(frames, sf, snr=20, center_freq=4000000000)
                self.assertEqual(data, payload * len(offsets))

    def test_007_other_sync_words(self):
        sf, pad = 7, np.zeros(20 * OS << 7)
        frames = [pad]
        for sync_word in ([0x13], [0x22], [0x21], [8, 18], [8, 14], [11, 16]):
            frames += [self._frame("wrong", sf, sync_word=sync_word)[::STEPS], pad]
        frames += [self._frame("right", sf, sync_word=[0x12])[::STEPS], pad]
        data, _, _ = self._receive(frames, sf, snr=20)
        self.assertEqual(data, b"right")

    def test_008_preamble_symbols_around_a_bin(self):
        """A preamble is also detected when its symbols are one bin above and below the right one, as with a stronger frame
        of another spreading factor. The difference from one symbol to the next can then be two."""
        sf, offsets = 7, range(0, 128, 8)  # in chips
        n = OS << sf
        frame = self._frame("LoRa!", sf)[::STEPS]
        frame = np.concatenate((np.tile(frame[:n], 4), frame))
        for i, shift in enumerate((0, 0, 1, -1, 0, 0, 1, -1)):
            frame[i * n:(i + 1) * n] *= np.exp(2j * np.pi * shift / n * np.arange(n))
        frames = [np.zeros(20 * n)]
        for offset in offsets:
            frames += [frame, np.zeros(16 * n + offset * OS + -len(frame) % n)]
        _, info, _ = self._receive(frames, sf, snr=20)
        self.assertEqual(len(info), len(offsets))

    def test_009_one_wrong_preamble_symbol(self):
        """A preamble symbol that is read wrong after the detection is not the first network identifier, also when it is the
        last one of the preamble. The second network identifier can be close to a preamble symbol (0x34 is 24 and 0 at SF5),
        or the same as the first one."""
        payload, preamble_len = b"LoRa!", 12
        for sf, sync_word in (7, [0x12]), (5, [0x34]), (7, [0x11]), (7, [16, 2]):
            n = OS << sf
            frame = self._frame(payload.decode(), sf, sync_word=sync_word)[::STEPS]
            frame = np.concatenate((np.tile(frame[:n], preamble_len - 8), frame))
            wrong_symbols, offsets = range(6, preamble_len), (0, 30, 60, 90)  # in chips
            frames = [np.zeros(20 * n)]
            for wrong, offset in itertools.product(wrong_symbols, offsets):
                disturbed = frame.copy()
                disturbed[wrong * n:(wrong + 1) * n] += 2 * frame[:n] * np.exp(2j * np.pi * 12 / n * np.arange(n))
                frames += [np.zeros(offset * OS), disturbed, np.zeros(20 * n)]
            with self.subTest(sf=sf, sync_word=sync_word):
                data, _, _ = self._receive(frames, sf, snr=20, sync_word=sync_word)
                self.assertEqual(data, payload * len(wrong_symbols) * len(offsets))

    def test_010_during_a_stronger_frame_of_another_sf(self):
        sf, other_sf, level, payload = 5, 9, 4, b"LoRa!"  # level in dB
        n, offsets = OS << sf, range(OS * STEPS)
        frame, other = self._frame(payload.decode(), sf), self._frame("another frame", other_sf)[:-64 * STEPS:STEPS]
        frames = [np.zeros(20 * n)]
        for offset in offsets:
            frames += [frame[offset::STEPS], np.zeros(20 * n + offset * n // len(offsets))]
        samples = np.concatenate(frames)
        other = 10 ** (level / 20) * np.resize(other, len(samples))
        for cfo in (0.3, -1.2, 2.7):  # of the other frames, in bins
            with self.subTest(cfo=cfo):
                shifted = other * np.exp(2j * np.pi * cfo / n * np.arange(len(samples)))
                data, _, _ = self._receive([samples + shifted], sf, snr=30)
                self.assertEqual(data, payload * len(offsets))

    def test_011_first_network_identifier_close_to_a_preamble_symbol(self):
        sf, payload = 7, b"LoRa!"
        n, cfos, offsets = OS << sf, (0, 0.25, 0.5, 0.75), range(0, OS * STEPS, 2)  # cfos in bins
        for symbol in (2, 126, 3, 125):
            frame = self._frame(payload.decode(), sf, sync_word=[symbol, 16])
            frames = [np.zeros(20 * n)]
            for cfo, offset in itertools.product(cfos, offsets):
                samples = frame[offset::STEPS]
                frames += [samples * np.exp(2j * np.pi * cfo / n * np.arange(len(samples))),
                           np.zeros(20 * n + offset * n // (OS * STEPS))]
            with self.subTest(symbol=symbol):
                # the highest possible center frequency, as this signal has no clock offset
                data, _, _ = self._receive(frames, sf, snr=20, sync_word=[symbol, 16], center_freq=4000000000)
                self.assertEqual(data, payload * len(cfos) * len(offsets))

    def test_012_spreading_factor_from_a_tag(self):
        """A new_frame tag on the first sample of a window changes the spreading factor."""
        payload = b"LoRa!"
        for sf, new_sf in (7, 9), (9, 7), (7, 5), (7, 7):
            with self.subTest(sf=sf, new_sf=new_sf):
                tag = gr.tag_t()
                tag.key, tag.value = pmt.intern("new_frame"), pmt.to_pmt({"sf": new_sf})
                frame, pad = self._frame(payload.decode(), new_sf)[::STEPS], np.zeros(20 * OS << new_sf)
                data, _, _ = self._receive([pad, frame, pad, frame, pad], sf, snr=20, tags=[tag])
                self.assertEqual(data, payload * 2)

    def test_013_first_network_identifier_like_a_preamble_symbol(self):
        """At SF5 and SF6, a symbol of the sync word can be zero because it wraps at 2^sf: the same as in the preamble."""
        payload, cfos, offsets = b"LoRa!", (-0.4, 0, 0.3), range(0, OS * STEPS, 4)  # cfos in bins
        for sf, sync_word in (5, 0x42), (5, 0x44), (5, 0x40), (6, 0x81), (6, 0x88):
            n = OS << sf
            frame = self._frame(payload.decode(), sf, sync_word=[sync_word])
            frames = [np.zeros(20 * n)]
            for cfo, offset in itertools.product(cfos, offsets):
                samples = frame[offset::STEPS]
                frames += [samples * np.exp(2j * np.pi * cfo / n * np.arange(len(samples))),
                           np.zeros(20 * n + offset * n // (OS * STEPS))]
            for invert_iq in (False, True):
                with self.subTest(sf=sf, sync_word=hex(sync_word), invert_iq=invert_iq):
                    samples = np.concatenate(frames)
                    # the highest possible center frequency, as this signal has no clock offset
                    data, _, _ = self._receive([samples.conj() if invert_iq else samples], sf, snr=20, sync_word=[sync_word],
                                               center_freq=4000000000, invert_iq=invert_iq)
                    self.assertEqual(data, payload * len(cfos) * len(offsets))

    def test_014_wrong_preamble_symbol_or_sync_word_when_the_first_identifier_is_like_the_preamble(self):
        sf, payload, sync_word = 5, b"LoRa!", 0x42
        n = OS << sf
        pad = np.zeros(20 * n)
        frame = self._frame(payload.decode(), sf, sync_word=[sync_word])[::STEPS]
        frames = [pad]
        for wrong, offset in itertools.product((5, 6, 7), (0, 10, 20, 30)):  # offset in chips
            disturbed = frame.copy()
            disturbed[wrong * n:(wrong + 1) * n] += 2 * frame[:n] * np.exp(2j * np.pi * 12 / n * np.arange(n))
            frames += [np.zeros(offset * OS), disturbed, pad]
        data, _, _ = self._receive(frames, sf, snr=20, sync_word=[sync_word])
        self.assertEqual(data, payload * 12)
        # the first symbol of 0x21 is the second one of 0x42
        frames = [pad]
        for other, offset in itertools.product((0x21, 0x12, 0x43, 0x22), (0, 10, 20, 30)):
            frames += [np.zeros(offset * OS), self._frame("wrong", sf, sync_word=[other])[::STEPS], pad]
        _, info, _ = self._receive(frames, sf, snr=20, sync_word=[sync_word])
        self.assertEqual(info, [])

    def test_015_downchirps_of_another_sync_word(self):
        """At SF5, the first symbol of 0x41 and both of 0x44 are the same as in the preamble. The receiver can take the
        downchirps and the symbols after them for the network identifiers then, often with the same value twice as in 0x33."""
        sf = 5
        n = OS << sf
        pad = np.zeros(20 * n)
        frames = [pad]
        for other in 0x41, 0x44:
            frame = self._frame("wrong", sf, sync_word=[other])[::STEPS]
            for cfo, offset in itertools.product(np.arange(-2, 2, 0.25), (0, 10, 20, 30)):  # in bins and chips
                frames += [np.zeros(offset * OS), frame * np.exp(2j * np.pi * cfo / n * np.arange(len(frame))), pad]
        _, info, _ = self._receive(frames, sf, snr=20, sync_word=[0x33])
        self.assertEqual(info, [])

    def test_016_spreading_factor_from_tags_at_any_sample(self):
        """The samples up to a new_frame tag are for the old spreading factor, those from there on for the new one. A frame
        that isn't complete at the tag doesn't disturb the next ones."""
        payload, samples, tags, n_complete = b"LoRa!", [np.zeros(1000)], [], 0
        frames = {}
        for sf in 5, 6, 7, 9:
            frame = self._frame(payload.decode(), sf)[::STEPS]
            frames[sf] = frame[:np.flatnonzero(np.abs(frame) > 0.5)[-1] + 1]  # without the zeros after it

        def add_tag(offset, sf):
            tag = gr.tag_t()
            tag.offset, tag.key, tag.value = offset, pmt.intern("new_frame"), pmt.to_pmt({"sf": sf})
            tags.append(tag)

        for sf, before, after, symbols in (  # samples before and after the tag, and symbols of the frame, None for all
                (9, 1111, 2222, None), (5, 3333, 777, None), (7, 0, 0, None), (6, 4321, 0, None), (9, 0, 99, 5),
                (7, 0, 1234, 15), (9, 0, 0, None), (5, 0, 0, 23), (9, 0, 0, 22.5), (5, 0, 555, None), (7, 1, 1, None)):
            samples.append(np.zeros(before))
            add_tag(sum(map(len, samples)), sf)
            samples.append(np.zeros(after))
            if symbols is None:
                add_tag(sum(map(len, samples)) + len(frames[sf]) // 2 + 7, sf)  # changes nothing
                n_complete += 1
            samples.append(frames[sf][:None if symbols is None else int(symbols * (OS << sf))])
        samples.append(np.zeros(20 * OS << 9))
        for soft_decoding in False, True:
            with self.subTest(soft_decoding=soft_decoding):
                data, _, _ = self._receive(samples, 7, snr=20, tags=tags, soft_decoding=soft_decoding)
                self.assertEqual(data.count(payload), n_complete)

    def test_017_weak_frames(self):
        """Noise often has the highest bin in some windows of the preamble, but not the highest sum of five windows."""
        for sf, snr in (7, -9), (8, -11.5):
            with self.subTest(sf=sf):
                self.assertGreaterEqual(self._receive_copies(sf, 60, snr), 56)

    def test_018_disturbed_preamble_symbols(self):
        """There are no five windows in a row with the same highest bin."""
        self.assertEqual(self._receive_copies(7, 20, 20, disturbed=[(3,), (4,)]), 20)
        self.assertGreaterEqual(self._receive_copies(7, 40, 20, disturbed=[(2, 6), (3, 7)]), 36)

    def test_019_strong_frames(self):
        """Three or four strong symbols are enough for a high sum, but the first estimates need five."""
        self.assertEqual(self._receive_copies(10, 100, 5), 100)

    def test_020_disturbed_network_identifiers(self):
        """The network identifiers don't have the highest bin, but they are there. Some frames are rejected as the other signal
        looks like a network identifier of another sync word."""
        for sf in 7, 9:
            with self.subTest(sf=sf):
                self.assertGreaterEqual(self._receive_copies(sf, 40, 20, disturbed=[(8,), (9,)]), 36)

    def test_021_disturbed_downchirp(self):
        """One right downchirp out of two is enough for the integer carrier frequency offset. With a wrong one the time offset
        is wrong too, and only a part of each symbol is used."""
        for sf in 7, 9:
            with self.subTest(sf=sf):
                n_right, log = self._receive_copies_with_log(sf, 40, 20, disturbed=[(10,), (11,)])
                self.assertEqual(n_right, 40)
                self.assertGreaterEqual(np.count_nonzero(abs(log[:, 1]) < 3), 38)  # in bins

    def test_022_noise(self):
        """The network identifiers must be higher than the noise too, not only similar to what was taken for upchirps."""
        noise = np.random.default_rng(22).standard_normal((2, 12000000), np.float32)
        _, headers, _ = self._receive([noise[0] + 1j * noise[1]], 5, sync_word=[0x12])
        self.assertLessEqual(len(headers), 3)

    def test_023_strong_frames_with_other_sync_words(self):
        """The last symbols of a frame can look like a preamble, and the noise after it like the network identifiers."""
        sf, n_copies = 5, 300
        n, rng = OS << sf, np.random.default_rng(sf)
        frames = [self._frame("other %d" % i, sf, sync_word=[word]) for i, word in enumerate((0x21, 0x23, 0x32, 0x43))]
        samples = [np.zeros(20 * n)]
        for frame in frames * n_copies:
            copy = frame[rng.integers(STEPS)::STEPS]
            copy = copy * np.exp(2j * np.pi * rng.uniform(-1, 1) / n * np.arange(len(copy)))
            samples += [copy, np.zeros(20 * n + rng.integers(n))]
        n_accepted = 0
        for sync_word in 0x34, 0x13:
            _, headers, _ = self._receive(samples, sf, snr=25, sync_word=[sync_word], center_freq=4000000000)
            n_accepted += len(headers)
        self.assertLessEqual(n_accepted, 3)

    def test_024_after_a_piece_of_another_preamble(self):
        """After a detection there, the upchirps of the frame are at the place of the network identifiers. Enough of them
        must be left to find the frame."""
        payload, n_frames = b"LoRa!", 40
        for sf in 5, 7, 9:
            n, rng = OS << sf, np.random.default_rng(sf)
            frame = self._frame(payload.decode(), sf)
            samples = [np.zeros(20 * n)]
            for i in range(n_frames):
                n_piece = int(rng.uniform(5.75, 6) * n)
                samples += [frame[:n_piece * STEPS:STEPS], frame[rng.integers(STEPS)::STEPS], np.zeros(20 * n)]
            with self.subTest(sf=sf):
                data, _, _ = self._receive(samples, sf, snr=20)
                self.assertEqual(data, payload * n_frames)

    def test_025_first_network_identifier_of_another_sync_word(self):
        """One right network identifier isn't enough, also when the detection was two bins off."""
        for sf in 7, 9:
            n = OS << sf
            frame = self._frame("LoRa!", sf, sync_word=[0x12])[::STEPS]
            before = frame[:3 * n] * np.exp(-2j * np.pi * 2 / n * np.arange(3 * n))
            samples = [np.zeros(20 * n)] + [before, frame, np.zeros(20 * n + 7)] * 20
            for sync_word, lowest, highest in (0x12, 16, 20), (0x13, 0, 0), (0x32, 0, 0):
                with self.subTest(sf=sf, sync_word=sync_word):
                    _, headers, _ = self._receive(samples, sf, snr=20, sync_word=[sync_word])
                    self.assertGreaterEqual(len(headers), lowest)
                    self.assertLessEqual(len(headers), highest)

    def test_026_gain_falls_during_the_preamble(self):
        """An automatic gain control reduces the signal and the noise, in one step or slowly."""
        gains = (("none", lambda t: 0 * t),
                 ("step of 12 dB", lambda t: 12 * (t >= 4)),
                 ("step of 12 dB before the second network identifier", lambda t: 12 * (t >= 9)),
                 ("step of 12 dB after the network identifiers", lambda t: 12 * (t >= 10)),
                 ("ramp of 12 dB", lambda t: 12 * np.clip((t - 1) / 5, 0, 1)),
                 ("ramp of 30 dB", lambda t: 30 * np.clip(t / 12, 0, 1)))
        n_frames = 32
        for sf in 5, 7, 9:
            n, rng = OS << sf, np.random.default_rng(123)
            samples, payloads = [np.zeros(20 * n)], [b"gain%d" % i for i in range(len(gains))]
            for payload, (_, attenuation) in zip(payloads, gains):
                frame = self._frame(payload.decode(), sf)[::STEPS]
                for i in range(n_frames):
                    copy = np.concatenate([frame, np.zeros(20 * n + i * n // n_frames)])
                    noise = rng.standard_normal(len(copy)) + 1j * rng.standard_normal(len(copy))
                    copy = copy + noise * np.sqrt(0.5 * 10 ** (-25 / 10))
                    samples.append(copy * 10 ** (-attenuation(np.arange(len(copy)) / n) / 20))
            data, _, _ = self._receive(samples, sf)
            for payload, (name, _) in zip(payloads, gains):
                with self.subTest(sf=sf, gain=name):
                    # one can be hidden by a false detection in the noise before it
                    self.assertGreaterEqual(data.count(payload), n_frames - 1)

    def test_027_gain_falls_during_a_stronger_frame_of_another_sf(self):
        """The other frame raises the mean of the bins, so no symbol stands out much from it."""
        gains = (("none", lambda t: 0 * t),
                 ("step of 12 dB", lambda t: 12 * (t >= 4)),
                 ("ramp of 12 dB", lambda t: 12 * np.clip((t - 1) / 5, 0, 1)))
        n_frames = 60
        for sf, other_sf, level in (5, 8, 6), (8, 11, 15):
            n, rng = OS << sf, np.random.default_rng(sf)
            payloads = [b"gain%d" % i for i in range(len(gains))]
            other = self._frame("another spreading factor", other_sf)[::STEPS]
            samples = [np.zeros(20 * n)]
            for payload, (_, attenuation) in zip(payloads, gains):
                frame = self._frame(payload.decode(), sf)[::STEPS]
                for i in range(n_frames):
                    copy = np.concatenate([frame, np.zeros(4 * n + rng.integers(n))]) * np.exp(2j * np.pi * rng.random())
                    start = rng.integers(len(other))
                    copy = copy + np.resize(np.roll(other, -start), len(copy)) * 10 ** (level / 20)
                    samples.append(copy * 10 ** (-attenuation(np.arange(len(copy)) / n) / 20))
            data, _, _ = self._receive(samples, sf, snr=40)
            for payload, (name, _) in zip(payloads, gains):
                with self.subTest(sf=sf, gain=name):
                    self.assertGreaterEqual(data.count(payload), 0.6 * n_frames)

    def test_028_other_sync_word_with_one_disturbed_identifier(self):
        """The sync word differs in one identifier, and another signal is at the place of the expected one."""
        n_frames = 20
        for sf in 5, 7, 9:
            n, rng = OS << sf, np.random.default_rng(sf)
            frame = self._frame("LoRa!", sf, sync_word=[0x12])[::STEPS]
            for sync_word, symbol in (0x13, 9), (0x32, 8):
                samples = [np.zeros(20 * n)]
                for _ in range(n_frames):
                    copy = frame.copy()
                    expected = frame[:n] * np.exp(2j * np.pi * (3 * 8 / n * np.arange(n) + rng.random()))
                    copy[symbol * n:(symbol + 1) * n] += 0.8 * expected
                    samples += [copy, np.zeros(10 * n + rng.integers(n))]
                for receiver, n_right in (0x12, n_frames), (sync_word, 0):
                    with self.subTest(sf=sf, disturbed=symbol, receiver=receiver):
                        data, _, _ = self._receive(samples, sf, snr=20, sync_word=[receiver])
                        self.assertEqual(data, b"LoRa!" * n_right)

    def test_029_same_symbols_with_any_input_buffer(self):
        """A carrier that drifts by some bins can give a time offset of more than half a chip. The first sample of each symbol
        was then read in front of the input, where a full buffer already contains later samples."""
        drift, time_constant = -3, 9  # in bins, and in symbols
        for sf in 5, 7:
            n = OS << sf
            frame, samples = self._frame("LoRa!", sf), []
            for cfo, offset in itertools.product(np.arange(-0.5, 0.5, 1 / 16), range(0, OS * STEPS, OS * STEPS // 16)):
                copy = frame[offset::STEPS]
                t = np.arange(len(copy)) / n
                phase = cfo * t + drift * time_constant * (1 - np.exp(-t / time_constant))
                samples += [np.zeros(20 * n + offset * n // (OS * STEPS)), copy * np.exp(2j * np.pi * phase)]
            samples.append(np.zeros(20 * n))
            symbols = []
            for input_buffer in 2 * sum(map(len, samples)), 4 * n:  # never full, and nearly always full
                self._receive(samples, sf, snr=30, input_buffer=input_buffer, center_freq=4000000000)
                symbols.append(self.symbols)
            with self.subTest(sf=sf):
                self.assertGreater(len(symbols[0]), 0)
                np.testing.assert_array_equal(symbols[0], symbols[1])

    def test_030_strong_symbol_of_another_sync_word(self):
        """The symbol that differs is stronger than the preamble, and another signal is at the place of the expected one."""
        n_frames = 60
        for sf in 5, 6, 7:
            n, rng = OS << sf, np.random.default_rng(sf)
            frame = self._frame("LoRa!", sf, sync_word=[0x12])[::STEPS]
            samples = [np.zeros(20 * n)]
            for _ in range(n_frames):
                copy = frame.copy()
                copy[9 * n:10 * n] *= 1.7
                copy[9 * n:10 * n] += 0.6 * frame[:n] * np.exp(2j * np.pi * (3 * 8 / n * np.arange(n) + rng.random()))
                samples += [copy, np.zeros(10 * n + rng.integers(n))]
            for receiver, lowest, highest in (0x12, n_frames, n_frames), (0x13, 0, 6):
                with self.subTest(sf=sf, receiver=receiver):
                    data, _, _ = self._receive(samples, sf, snr=15, sync_word=[receiver])
                    self.assertGreaterEqual(data.count(b"LoRa!"), lowest)
                    self.assertLessEqual(data.count(b"LoRa!"), highest)

    def test_031_wrong_carrier_frequency_and_disturbed_identifier(self):
        """Another signal next to the last preamble symbol makes the integer carrier frequency offset wrong by one bin. The
        network identifiers must still fit better than another signal that looks like one of another sync word."""
        sf, n_copies = 6, 40
        n, rng = OS << sf, np.random.default_rng(sf)
        frame = self._frame("LoRa!", sf)
        samples = [np.zeros(20 * n)]
        for step, symbol in list(itertools.product((-1, 1), (0, 24, 32))) * n_copies:
            copy = frame[rng.integers(STEPS)::STEPS].copy()
            upchirp = copy[:n].copy()
            for i, level, value in (7, 1.5, step), (9, 0.8, symbol):
                copy[i * n:(i + 1) * n] += level * upchirp * np.exp(2j * np.pi * (value / n * np.arange(n) + rng.random()))
            copy = copy * np.exp(2j * np.pi * rng.uniform(-0.3, 0.3) / n * np.arange(len(copy)))
            samples += [copy, np.zeros(10 * n + rng.integers(n))]
        data, _, _ = self._receive(samples, sf, snr=20, center_freq=4000000000, soft_decoding=True)
        self.assertGreaterEqual(data.count(b"LoRa!"), 0.95 * 6 * n_copies)


if __name__ == "__main__":
    gr_unittest.run(qa_frame_sync)
