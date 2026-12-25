#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Bandwidths of the SX128x, which the LR20xx has too: mirrored spectrum."""

from gnuradio import gr_unittest

from qa_long_interleaving import BW, LoraTestCase, read_ci16


class qa_wide_bandwidths(LoraTestCase):

    def test_001_real_lr2021_iq(self):
        """An LR2021 set to standard IQ mirrors the spectrum at 812.5 kHz. Recorded with a LimeSDR over a cable."""
        for invert_iq, soft_decoding in ((True, False), (True, True), (False, False)):
            with self.subTest(invert_iq=invert_iq, soft_decoding=soft_decoding):
                self.assertEqual(self._receive(read_ci16("lr2021_812khz_sf7_cr45.ci16"), center_freq=915000000, bw=BW,
                                               samp_rate=2 * BW, sf=7, soft_decoding=soft_decoding, invert_iq=invert_iq),
                                 "0310658aafd4f91e43688db2d7" if invert_iq else "")

    def test_002_loopback_inverted_iq(self):
        for sf, cr, impl_head in ((5, 1, False), (5, 7, True), (6, 4, True), (7, 3, False), (8, 5, False), (10, 2, True)):
            with self.subTest(sf=sf, cr=cr, impl_head=impl_head):
                self._loopback(sf=sf, cr=cr, impl_head=impl_head, has_crc=True, pay_len=21, invert_iq=True)


if __name__ == "__main__":
    gr_unittest.run(qa_wide_bandwidths)
