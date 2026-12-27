#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Synchronisation of frames near the sensitivity limit. In its own file, as qa_frame_sync needs most of the shared memory
segments Linux allows for its receivers."""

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


if __name__ == "__main__":
    gr_unittest.run(qa_weak_frames)
