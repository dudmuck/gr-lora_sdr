#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Synchronisation of frames near the sensitivity limit. In its own file, as qa_frame_sync needs most of the shared memory
segments Linux allows for its receivers."""

import itertools
import os
from unittest import mock

import numpy as np
from gnuradio import gr_unittest

from qa_frame_sync import OS, STEPS, FrameSyncTestCase


class qa_weak_frames(FrameSyncTestCase):

    def test_001_weak_frames_between_two_bins(self):
        """With such time and frequency offsets, the two bins next to the preamble have only 40% of its power each."""
        sf, n_frames, payload = 7, 200, b"LoRa!"
        n, rng = OS << sf, np.random.default_rng(1)
        frame = self._frame(payload.decode(), sf)[::STEPS]
        samples = [np.zeros(20 * n)]
        for _ in range(n_frames):  # windows and frames are a whole number of chips apart
            samples += [frame * np.exp(2j * np.pi * rng.choice((-0.5, 0.5)) / n * np.arange(len(frame))),
                        np.zeros(10 * n + rng.integers(n // OS) * OS + -len(frame) % OS)]
        data, _, _ = self._receive(samples, sf, snr=-10, center_freq=4000000000, soft_decoding=True)
        self.assertGreaterEqual(data.count(payload), 0.87 * n_frames)

    def test_002_several_wrong_preamble_symbols(self):
        """Symbols that don't look like the preamble must not be counted as network identifiers."""
        for sf in 7, 9:
            for disturbed, n_right in ((5, 6), 38), ((5, 6, 7), 32):
                with self.subTest(sf=sf, disturbed=disturbed):
                    self.assertGreaterEqual(self._receive_copies(sf, 40, 20, disturbed=[disturbed]), n_right)

    def test_003_synchronisation_of_weak_frames(self):
        """Most frames at the sensitivity limit have a symbol before the payload that is read wrong."""
        for sf, snr, n_right in (5, -4, 187), (7, -10, 190):
            with self.subTest(sf=sf):
                self.assertGreaterEqual(self._receive_copies(sf, 200, snr), n_right)

    def test_004_other_sync_word_with_few_chips(self):
        """With 32 bins, other parts of a frame often look a bit like the end of a preamble."""
        sf, n_frames = 5, 1400
        n, rng = OS << sf, np.random.default_rng(1)
        frame = self._frame("other sync word", sf, sync_word=[0x12])
        samples = [np.zeros(20 * n)]
        for _ in range(n_frames):
            copy = frame[rng.integers(STEPS)::STEPS]
            samples += [copy * np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(copy))),
                        np.zeros(10 * n + rng.integers(n))]
        for sync_word in 0x13, 0x32, 0x34:
            with self.subTest(sync_word=hex(sync_word)):
                _, headers, _ = self._receive(samples, sf, snr=3, sync_word=[sync_word], center_freq=4000000000)
                self.assertLessEqual(len(headers), 0.018 * n_frames)

    def test_005_symbols_start_between_two_samples(self):
        """All the power of a symbol is in one bin only when it begins at the right time."""
        sf = 7
        n = 1 << sf
        chips = np.arange(n)
        downchirp = np.exp(-2j * np.pi * (chips ** 2 / (2 * n) - chips / 2))
        frame = self._frame("LoRa! " * 5, sf)
        frames = [np.zeros(20 * OS * n)]
        for offset in range(OS * STEPS):
            frames += [frame[offset::STEPS], np.zeros(20 * OS * n)]
        for invert_iq in False, True:
            with self.subTest(invert_iq=invert_iq):
                samples = np.concatenate(frames)
                self._receive([samples.conj() if invert_iq else samples], sf, snr=50, invert_iq=invert_iq)
                symbols = self.symbols.reshape(-1, n)
                self.assertGreater(len(symbols), 30 * OS * STEPS)
                power = np.abs(np.fft.fft(symbols * downchirp)) ** 2
                share = power.max(axis=1) / power.sum(axis=1)
                self.assertGreater(share.min(), 0.99)

    def test_006_other_sync_word_with_a_disturbed_identifier(self):
        """Noise is often higher than a weak network identifier, but a clearly stronger one belongs to another sync word."""
        payload, n_accepted = b"LoRa!", 0
        for sf, snr, n_frames in (5, -3, 1200), (7, -9, 600):
            n, rng = OS << sf, np.random.default_rng(sf)
            frame = self._frame(payload.decode(), sf, sync_word=[0x12])
            samples = [np.zeros(20 * n)]
            for i in range(n_frames):
                copy = frame[rng.integers(STEPS)::STEPS].copy()
                # half the amplitude of the frame, where 0x32 and 0x13 have the identifier that isn't the same
                expected = copy[:n] * np.exp(2j * np.pi * (3 * 8 / n * np.arange(n) + rng.random()))
                copy[(8 + i % 2) * n:(9 + i % 2) * n] += 0.5 * expected
                copy *= np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(copy)))
                samples += [copy, np.zeros(10 * n + rng.integers(n))]
            for sync_word in 0x12, 0x32, 0x13:
                data, _, _ = self._receive(samples, sf, snr=snr, sync_word=[sync_word], center_freq=4000000000, soft_decoding=True)
                if sync_word == 0x12:
                    with self.subTest(sf=sf):
                        self.assertGreaterEqual(data.count(payload), 0.965 * n_frames)
                else:
                    n_accepted += data.count(payload)
        self.assertLessEqual(n_accepted, 100)  # of 1800

    def test_007_other_sync_word_with_the_wrong_phase(self):
        """Another signal is as strong as the network identifier, and at the place of the expected one. Only its phase doesn't
        fit to the preamble, except by chance."""
        payload, n_frames = b"LoRa!", 200
        for sf, snr in (5, 3), (7, -3), (9, -9):
            n, rng = OS << sf, np.random.default_rng(sf)
            frame = self._frame(payload.decode(), sf, sync_word=[0x12])
            samples = [np.zeros(20 * n)]
            for i in range(n_frames):
                copy = frame[rng.integers(STEPS)::STEPS].copy()
                # where 0x32 and 0x13 have the identifier that isn't the same
                copy[(8 + i % 2) * n:(9 + i % 2) * n] += copy[:n] * np.exp(2j * np.pi * (3 * 8 / n * np.arange(n) + rng.random()))
                copy *= np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(copy)))
                samples += [copy, np.zeros(10 * n + rng.integers(n))]
            for sync_word in 0x12, 0x32, 0x13:
                data, _, _ = self._receive(samples, sf, snr=snr, sync_word=[sync_word], center_freq=4000000000, soft_decoding=True)
                with self.subTest(sf=sf, sync_word=hex(sync_word)):
                    if sync_word == 0x12:
                        self.assertGreaterEqual(data.count(payload), 0.88 * n_frames)
                    else:
                        self.assertLessEqual(data.count(payload), 0.1 * n_frames)

    def test_008_long_weak_preambles(self):
        """The search for the end of the preamble goes on as long as there are upchirps."""
        sf, n_frames, payload = 7, 200, b"LoRa!"
        n, rng = OS << sf, np.random.default_rng(1)
        frame = self._frame(payload.decode(), sf)
        samples = [np.zeros(20 * n)]
        for _ in range(n_frames):  # 72 upchirps instead of 8
            copy = frame[rng.integers(STEPS)::STEPS]
            copy = np.concatenate([np.tile(copy[:n], 64), copy])
            samples += [copy * np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(copy))),
                        np.zeros(10 * n + rng.integers(n))]
        data, _, _ = self._receive(samples, sf, snr=-10, center_freq=4000000000, soft_decoding=True)
        self.assertGreaterEqual(data.count(payload), 0.97 * n_frames)

    def test_009_search_ends_in_noise(self):
        """After a false detection, the receiver soon goes on with many windows per call."""
        sf, n_windows = 5, 100000
        with mock.patch.dict(os.environ, GR_CONF_PERFCOUNTERS_ON="True"):
            self._receive([np.zeros(n_windows * (OS << sf))], sf, snr=0, center_freq=4000000000)
        if self.n_calls is None:
            self.skipTest("GNU Radio without performance counters")
        self.assertLess(self.n_calls, 0.1 * n_windows)

    def test_010_second_attempt_with_the_crc(self):
        """Most weak frames with a wrong CRC have one wrong block, which can be replaced. These frames are marked."""
        sf, n_frames, payload = 7, 200, bytes(range(65, 95))
        n = OS << sf
        for impl_head, n_right in (False, 180), (True, 185):
            with self.subTest(impl_head=impl_head):
                rng = np.random.default_rng(10)
                frame = self._frame(payload.decode(), sf, impl_head=impl_head)
                samples = [np.zeros(20 * n)]
                for _ in range(n_frames):
                    copy = frame[rng.integers(STEPS)::STEPS]
                    samples += [copy * np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(copy))),
                                np.zeros(10 * n + rng.integers(n))]
                data, _, _ = self._receive(samples, sf, snr=-11, center_freq=4000000000, soft_decoding=True,
                                           impl_head=impl_head, pay_len=len(payload))
                self.assertGreaterEqual(data.count(payload), n_right)
                corrected = [info["crc_valid"] for info in self.frame_info if info["crc_corrected"]]
                self.assertTrue(all(corrected))
                self.assertLess(data.count(payload) - len(corrected), n_right)

    def test_011_strong_symbol_of_another_sync_word(self):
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

    def test_012_wrong_carrier_frequency_and_disturbed_identifier(self):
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

    def test_013_weak_end_of_the_preamble(self):
        """The search for the end of a preamble also accepts symbols that are weaker than the rest of the frame."""
        for sf, snr, minimum in (5, -2, 142), (7, -8, 130), (9, -14, 116):
            payload, n, rng = b"LoRa!", OS << sf, np.random.default_rng(1)
            frame = self._frame(payload.decode(), sf)
            frames = [np.zeros(20 * n)]
            for _ in range(200):
                samples = frame[rng.integers(STEPS)::STEPS]
                samples = samples * np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(samples)))
                samples[8 * n:12 * n + n // 4] *= 10 ** (-5 / 20)
                frames += [samples, np.zeros(10 * n + rng.integers(n))]
            data, _, _ = self._receive(frames, sf, snr=snr, center_freq=4000000000, soft_decoding=True)
            with self.subTest(sf=sf):
                self.assertGreaterEqual(data.count(payload), minimum)


if __name__ == "__main__":
    gr_unittest.run(qa_weak_frames)
