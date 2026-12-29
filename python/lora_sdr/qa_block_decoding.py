#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Soft decoding of whole interleaver blocks (block_decoder), with known symbol timing."""

import numpy as np
from gnuradio import blocks, gr, gr_unittest

from qa_long_interleaving import frame_info_tag, lora_sdr

# SF, CR, reduced rate, SNR (dB), highest number of blocks with an error, of 1000 (300 at SF9)
LIMITS = ((7, 1, False, -11, 80), (7, 2, False, -11.5, 60), (7, 3, False, -12.5, 90), (7, 4, False, -13, 90), (6, 1, False, -8.5, 75),
          (5, 4, False, -8, 130), (9, 1, True, -17, 70), (9, 4, True, -18.5, 60))
PARITY = (0b0111, 0b1110, 0b1011, 0b1101)  # data bits in the parity bits of the Hamming encoder


def rotate_right(values, n, bits):
    n %= bits
    return ((values >> n) | (values << (bits - n))) & ((1 << bits) - 1)


def encode(data, cr, bits):
    """Data symbols (blocks x 4) -> values of all symbols (blocks x (4 + cr)), before Gray demapping in the transmitter.

    Bit c of all symbols, rotated by their position, is codeword c.
    """
    masks = [0b1111] if cr == 1 else PARITY[:cr]
    parity = [np.bitwise_xor.reduce(data[:, [i for i in range(4) if m >> i & 1]], axis=1) for m in masks]
    code = np.concatenate([data, np.stack(parity, axis=1)], axis=1)
    gray = np.stack([rotate_right(code[:, i], i, bits) for i in range(4 + cr)], axis=1)
    values = gray.copy()
    for shift in (1, 2, 4, 8):
        values ^= values >> shift
    return values


class qa_block_decoding(gr_unittest.TestCase):

    def _modulate(self, values, sf, reduced, freq_offset=0, time_offset=0):
        """Symbol values -> samples (symbols x 2^sf), with an offset in bins and one in chips"""
        n = 1 << sf
        t = np.arange(n) + time_offset
        bins = (4 * values if reduced else values).reshape(-1, 1) + 1
        wrap = np.maximum(t - (n - bins), 0)  # whole periods without a time offset
        return np.exp(2j * np.pi * (t * t / (2 * n) - t / 2 + (bins + freq_offset) * t / n - wrap))

    def _decode(self, samples, sf, cr, reduced, soft_decoding=True):
        """Samples of blocks -> codewords' data after fft_demod ... hamming_dec"""
        header = self._modulate(np.zeros(8, int), sf, True)
        tags = [frame_info_tag(0, is_header=True, sf=sf, cfo_int=0, cfo_frac=0.0, legacy_sf56=True),
                frame_info_tag(8 << sf, is_header=False, err=0, cr=cr, pay_len=255, crc=0, symb_numb=8 + len(samples),
                               ldro=reduced)]
        src = blocks.vector_source_c(np.concatenate([header, samples]).ravel().astype(np.complex64).tolist(), False, 1, tags)
        sink = blocks.vector_sink_b()
        tb = gr.top_block()
        tb.connect(src, lora_sdr.fft_demod(soft_decoding, True), lora_sdr.gray_mapping(soft_decoding),
                   lora_sdr.deinterleaver(soft_decoding), lora_sdr.hamming_dec(soft_decoding), sink)
        tb.run()
        out = np.array(sink.data())
        n_blocks, codewords = len(samples) // (4 + cr), sf - 2 if reduced else sf
        self.assertEqual(len(out), sf - 2 + n_blocks * codewords)
        return out[sf - 2:].reshape(n_blocks, codewords)

    def _wrong_blocks(self, sf, cr, reduced, snr_db, n_blocks=1000, disturb=None, **offset):
        rng = np.random.default_rng(1)
        n, bits = 1 << sf, sf - 2 if reduced else sf
        values = encode(rng.integers(0, 1 << bits, (n_blocks, 4)), cr, bits)
        expected = self._decode(self._modulate(values, sf, reduced), sf, cr, reduced)
        samples = self._modulate(values, sf, reduced, **offset)
        noise = rng.standard_normal((len(samples), n)) + 1j * rng.standard_normal((len(samples), n))
        samples = samples + noise * np.sqrt(10 ** (-snr_db / 10) / 2)
        if disturb:
            disturb(samples.reshape(n_blocks, 4 + cr, n), rng)
        return int(np.any(self._decode(samples, sf, cr, reduced) != expected, axis=1).sum())

    def test_001_without_noise(self):
        """All coding rates, and the same result as with hard decoding."""
        rng = np.random.default_rng(1)
        for sf, reduced in ((5, False), (6, False), (5, True), (7, False), (7, True), (12, False), (12, True)):
            for cr in (1, 2, 3, 4):
                with self.subTest(sf=sf, cr=cr, reduced=reduced):
                    bits = sf - 2 if reduced else sf
                    values = encode(rng.integers(0, 1 << bits, (4 if sf == 12 else 50, 4)), cr, bits)
                    samples = self._modulate(values, sf, reduced)
                    np.testing.assert_array_equal(self._decode(samples, sf, cr, reduced),
                                                  self._decode(samples, sf, cr, reduced, soft_decoding=False))

    def test_002_wrong_strongest_bin(self):
        """In two symbols at CR 4/5, and in four at 4/8, another value is stronger than the true one (0 dB SNR)."""
        rng = np.random.default_rng(2)
        for cr, n_wrong in ((1, 2), (4, 4)):
            with self.subTest(cr=cr):
                values = encode(rng.integers(0, 128, (40, 4)), cr, 7)
                samples = self._modulate(values, 7, False)
                expected = self._decode(samples, 7, cr, False)
                other = self._modulate((values + rng.integers(1, 128, values.shape)) % 128, 7, False)
                for block in range(len(values)):
                    wrong = rng.permutation(4 + cr)[:n_wrong] + block * (4 + cr)
                    samples[wrong] += 1.1 * other[wrong]
                samples += (rng.standard_normal(samples.shape) + 1j * rng.standard_normal(samples.shape)) * np.sqrt(0.5)
                np.testing.assert_array_equal(self._decode(samples, 7, cr, False), expected)

    def test_003_noise(self):
        """Blocks with an error. Decoding every codeword on its own gives at least twice as many."""
        for sf, cr, reduced, snr, limit in LIMITS:
            with self.subTest(sf=sf, cr=cr, reduced=reduced):
                self.assertLessEqual(self._wrong_blocks(sf, cr, reduced, snr, 1000 if sf < 9 else 300), limit)

    def test_004_disturbed_symbol(self):
        """A strong tone in one symbol of every block spreads over all bins. The others are enough at CR 4/5."""
        def tone(samples, rng):
            for block in samples:
                n = block.shape[1]
                block[rng.integers(len(block))] += 10 * np.exp(2j * np.pi * rng.random() * np.arange(n))
        self.assertLessEqual(self._wrong_blocks(7, 1, False, -9.5, disturb=tone), 90)

    def test_005_gain_change(self):
        """The gain changes by 12 dB at the start of a symbol, up or down."""
        def step(samples, rng):
            for block in samples:
                block[rng.integers(1, len(block)):] *= rng.choice((0.25, 4))
        self.assertLessEqual(self._wrong_blocks(7, 1, False, -10.5, disturb=step), 25)

    def test_007_offset_at_reduced_rate(self):
        """After a drift, all symbols of a block have the same offset, which can also be between two of the four bins."""
        for limit, offsets in ((30, (dict(), dict(freq_offset=-1), dict(freq_offset=2))),
                               (100, (dict(freq_offset=-.5), dict(freq_offset=.5), dict(time_offset=-.5), dict(time_offset=.5)))):
            for offset in offsets:
                with self.subTest(**offset):
                    self.assertLessEqual(self._wrong_blocks(9, 1, True, -17, 400, **offset), limit)

    def _demodulate(self, frames, soft_decoding, max_log_approx):
        """Frames (sf, cr, symbols x 2^sf samples), the first 8 symbols are the header -> output of one fft_demod block"""
        tags, offset = [], 0
        for sf, cr, samples in frames:
            tags += [frame_info_tag(offset, is_header=True, sf=sf, cfo_int=0, cfo_frac=0.0, legacy_sf56=True),
                     frame_info_tag(offset + (8 << sf), is_header=False, err=0, cr=cr, pay_len=255, crc=0,
                                    symb_numb=len(samples), ldro=False)]
            offset += samples.size
        samples = np.concatenate([samples.ravel() for _, _, samples in frames]).astype(np.complex64)
        src = blocks.vector_source_c(samples.tolist(), False, 1, tags)
        demod = lora_sdr.fft_demod(soft_decoding, max_log_approx)
        size = demod.output_signature().sizeof_stream_item(0)
        sink = blocks.vector_sink_b(size)
        tb = gr.top_block()
        tb.connect(src, demod, sink)
        tb.run()
        return np.array(sink.data(), np.uint8).reshape(-1, size)

    def test_006_spreading_factor_changes(self):
        """Frames with other spreading factors before them give the same output as alone. CR 4/4 has no block decoding."""
        rng = np.random.default_rng(6)
        frames, values = [], []
        for sf, cr in ((7, 1), (12, 0), (5, 4), (11, 2), (6, 0), (7, 0), (8, 3), (12, 1), (9, 0), (10, 4), (5, 0)):
            values.append(rng.integers(0, 1 << sf, 2 * (4 + cr)))
            samples = np.concatenate([self._modulate(np.zeros(8, int), sf, True), self._modulate(values[-1], sf, False)])
            samples += (rng.standard_normal(samples.shape) + 1j * rng.standard_normal(samples.shape)) * np.sqrt(0.5)
            frames.append((sf, cr, samples))
        for soft_decoding, max_log_approx in ((False, True), (True, True), (True, False)):
            with self.subTest(soft_decoding=soft_decoding, max_log_approx=max_log_approx):
                alone = [self._demodulate([frame], soft_decoding, max_log_approx) for frame in frames]
                np.testing.assert_array_equal(self._demodulate(frames, soft_decoding, max_log_approx), np.concatenate(alone))
                for out, sent in zip(alone, values):
                    self.assertEqual(len(out), 8 + len(sent))
                    if not soft_decoding:
                        np.testing.assert_array_equal(out.copy().view(np.uint16).ravel()[8:], sent)


if __name__ == "__main__":
    gr_unittest.run(qa_block_decoding)
