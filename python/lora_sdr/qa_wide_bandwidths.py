#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Bandwidths of the SX128x, which the LR20xx has too: mirrored spectrum and low datarate optimisation."""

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

    def test_003_automatic_ldro(self):
        for bw, on in ((125000, (11, 12)), (203125, (11, 12)), (250000, (12,)), (406250, (11, 12)), (500000, ()),
                       (812500, (11, 12)), (812000, (11, 12)), (1000000, ())):
            for sf in (10, 11, 12):
                with self.subTest(bw=bw, sf=sf):
                    payload = "0b30557a9fc4e90e33587da2c7"
                    auto, off, ldro = (self._encode(payload, 13, sf, 1, False, True, mode, bw=bw)[:13] for mode in (2, 0, 1))
                    self.assertNotEqual(off, ldro)
                    self.assertEqual(auto, ldro if sf in on else off)

    def test_004_loopback_automatic_ldro(self):
        for sf, cr in ((10, 1), (11, 1), (11, 7), (12, 5)):
            with self.subTest(sf=sf, cr=cr):
                self._loopback(sf=sf, cr=cr, impl_head=False, has_crc=True, pay_len=21, ldro=2, samp_rate=2 * BW, n_frames=2)


if __name__ == "__main__":
    gr_unittest.run(qa_wide_bandwidths)
