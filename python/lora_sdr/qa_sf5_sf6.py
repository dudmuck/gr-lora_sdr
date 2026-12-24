#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""The two frame formats of SF5 and SF6: SX126x and later transceivers, and SX127x (legacy_sf56).

Reference data come from an LR1110 (915 MHz, 125 kHz), sending known payloads, recorded with a
LimeSDR over a cable. The legacy frames were sent in its SX127x compatible mode.
"""

import json
import os

from gnuradio import gr_unittest

from qa_long_interleaving import DATA_DIR, LoraTestCase, lora_sdr, read_ci16

# In the format of sx1262_li_symbols.json. The two fine-synchronisation symbols are left out.
with open(os.path.join(DATA_DIR, "lr1110_sf56_symbols.json")) as f:
    LR1110_FRAMES = json.load(f)


def parameters(frame):
    """What identifies a frame in the output of a failed test."""
    return dict({key: v for key, v in frame.items() if key not in ("symbols", "payload")}, pay_len=len(frame["payload"]) // 2)


def filled_symbols(frame):
    """Number of symbols before a last block with unused codewords, which transceivers don't fill with zeros."""
    if frame["cr"] > 4:
        return len(frame["symbols"])
    sf = frame["sf"]
    codewords = len(frame["payload"]) + 4 * frame["has_crc"] + (0 if frame["impl_head"] else 5)
    unused = (codewords - (sf - 2 if frame["legacy_sf56"] else sf)) % (sf - 2 if frame["ldro"] else sf)
    return len(frame["symbols"]) - (4 + frame["cr"] if unused else 0)


class qa_sf5_sf6(LoraTestCase):

    def test_001_decode_lr1110_symbols(self):
        for frame in LR1110_FRAMES:
            with self.subTest(**parameters(frame)):
                self.assertEqual(self._decode(frame), (frame["payload"], True if frame["has_crc"] else None))

    def test_002_encode_lr1110_symbols(self):
        """The transmit chain makes the same symbols as an LR1110."""
        for frame in LR1110_FRAMES:
            with self.subTest(**parameters(frame)):
                symbols = self._encode(frame["payload"], len(frame["symbols"]), frame["sf"], frame["cr"], frame["impl_head"],
                                       frame["has_crc"], frame["ldro"], frame["legacy_sf56"])
                self.assertEqual(len(symbols), len(frame["symbols"]))
                n = filled_symbols(frame)
                self.assertEqual(symbols[:n], frame["symbols"][:n])

    def test_003_real_lr1110_iq(self):
        for name, settings in (
                ("lr1110_sf5_cr45_sync34.ci16", dict(sf=5, samp_rate=500000, sync_word=[0x34])),
                ("lr1110_sf6_cr48_sync12.ci16", dict(sf=6, samp_rate=250000)),
                ("lr1110_sf6_legacy.ci16", dict(sf=6, samp_rate=250000, impl_head=True, pay_len=13, legacy_sf56=True))):
            for soft_decoding in (False, True):
                with self.subTest(name, soft_decoding=soft_decoding):
                    self.assertEqual(self._receive(read_ci16(name), center_freq=915000000, bw=125000,
                                                   soft_decoding=soft_decoding, **settings),
                                     "0b30557a9fc4e90e33587da2c7")

    def test_004_loopback(self):
        for sf in (5, 6):
            for cr in range(5):
                for impl_head in (False, True):
                    with self.subTest(sf=sf, cr=cr, impl_head=impl_head):
                        self._loopback(sf=sf, cr=cr, impl_head=impl_head, has_crc=True, pay_len=21, ldro=cr % 2,
                                       soft_decoding=cr > 2)

    def test_005_loopback_legacy(self):
        for sf in (5, 6):
            for cr in range(5):
                with self.subTest(sf=sf, cr=cr):
                    self._loopback(sf=sf, cr=cr, has_crc=True, pay_len=21, ldro=cr % 2, soft_decoding=cr > 2, legacy_sf56=True)

    def test_006_loopback_payload_lengths(self):
        """Down to frames that end in the first block."""
        for sf in (5, 6):
            for pay_len, impl_head, has_crc in ((1, True, False), (1, False, False), (2, True, False), (3, True, False),
                                                (1, True, True), (1, False, True), (2, False, True),
                                                (255, False, True), (255, True, True)):
                with self.subTest(sf=sf, pay_len=pay_len, impl_head=impl_head, has_crc=has_crc):
                    self._loopback(sf=sf, cr=1, impl_head=impl_head, has_crc=has_crc, pay_len=pay_len)

    def test_007_loopback_sync_words(self):
        """The values of the sync word symbols wrap at 2^sf, also to 0."""
        for sf in (5, 6):
            for sync_word in ([0x34], [0x56], [0x2B], [0xF1], [0x41], [24, 32]):
                with self.subTest(sf=sf, sync_word=sync_word):
                    self._loopback(sf=sf, cr=1, impl_head=False, has_crc=True, pay_len=13, sync_word=sync_word, n_frames=3)

    def test_008_invalid_legacy_parameters(self):
        """SX127x have no explicit header at SF6, and no long interleaving."""
        for block in (lora_sdr.lora_sdr_lora_tx, lora_sdr.lora_sdr_lora_rx):
            for impl_head, cr in ((False, 1), (True, 5)):
                with self.subTest(block.__name__, impl_head=impl_head, cr=cr), self.assertRaises(ValueError):
                    block(sf=6, impl_head=impl_head, cr=cr, legacy_sf56=True)
            block(sf=7, impl_head=False, cr=5, legacy_sf56=True)  # no effect from SF7 on


if __name__ == "__main__":
    gr_unittest.run(qa_sf5_sf6)
