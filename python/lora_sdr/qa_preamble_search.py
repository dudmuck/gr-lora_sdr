#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""frame_sync searches several windows per call when there is enough input. This must not change what it receives."""

import numpy as np
import pmt
from gnuradio import gr, gr_unittest

from qa_frame_sync import OS, STEPS, FrameSyncTestCase


class qa_preamble_search(FrameSyncTestCase):

    def test_001_any_number_of_windows_per_call(self):
        payload, n_frames = b"LoRa!", 150
        for sf, snr, small, n_right in (5, -3, 512, 135), (7, -9, 1024, 135):  # up to 3 windows per call, and only one
            n, rng = OS << sf, np.random.default_rng(sf)
            frame = self._frame(payload.decode(), sf)
            frames = []
            for _ in range(n_frames):
                samples = frame[rng.integers(STEPS)::STEPS]
                frames += [np.zeros(rng.integers(40 * n)),
                           samples * np.exp(2j * np.pi * rng.uniform(-2, 2) / n * np.arange(len(samples)))]
            frames.append(np.zeros(20 * n))
            results = []
            for input_buffer in small, 64 * n:
                data, headers, log = self._receive(frames, sf, snr=snr, input_buffer=input_buffer, center_freq=4000000000,
                                                   soft_decoding=True)
                results.append((self.symbols, headers, log, data))
            with self.subTest(sf=sf):
                self.assertGreaterEqual(results[0][3].count(payload), n_right)
                for one, other in zip(*results):
                    np.testing.assert_array_equal(one, other)

    def test_002_spreading_factor_changes_during_the_search(self):
        """The first sample of a frame has the tag for its spreading factor, any number of windows after the last frame."""
        payload, rng, samples, tags, n_frames = b"LoRa!", np.random.default_rng(1), [], [], 60
        sfs = 9, 5, 7
        frames = {sf: self._frame(payload.decode(), sf)[::STEPS] for sf in sfs}
        position = 0
        for i in range(n_frames):
            sf, last_sf = sfs[i % 3], sfs[i % 3 - 1]
            samples += [np.zeros(rng.integers(20 * OS << last_sf)), frames[sf]]
            tag = gr.tag_t()
            tag.offset = position + len(samples[-2])
            tag.key, tag.value = pmt.intern("new_frame"), pmt.to_pmt({"sf": sf})
            tags.append(tag)
            position += len(samples[-2]) + len(samples[-1])
        samples.append(np.zeros(20 * OS << sf))
        data, _, _ = self._receive(samples, sfs[-1], snr=10, tags=tags)
        self.assertEqual(data, payload * n_frames)


if __name__ == "__main__":
    gr_unittest.run(qa_preamble_search)
