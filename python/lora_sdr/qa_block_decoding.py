#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Soft decoding of whole interleaver blocks (block_decoder), with known symbol timing."""

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_long_interleaving import frame_info_tag, lora_sdr

# SF, CR, reduced rate, SNR (dB), highest number of blocks with an error, of 1000 (300 at SF9)
LIMITS = ((7, 1, False, -11, 80), (7, 2, False, -11.5, 60), (7, 3, False, -12.5, 90), (7, 4, False, -13, 90), (6, 1, False, -8.5, 75),
          (5, 4, False, -8, 130), (9, 1, True, -17, 70), (9, 4, True, -18.5, 60))
PARITY = (0b0111, 0b1110, 0b1011, 0b1101)  # data bits in the parity bits of the Hamming encoder
HEADER_PARITY = (0x8E1, 0x49A, 0x257, 0x12F)  # bits of the first three header nibbles in the last one, the highest bit first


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

    def _header(self, pay_len, cr):
        """Nibbles of the explicit header of a frame with CRC"""
        info = pay_len << 4 | cr << 1 | 1
        checksum = [bin(info & mask).count("1") & 1 for mask in (0xF00, *HEADER_PARITY)]
        return [info >> 8, info >> 4 & 0xF, info & 0xF, checksum[0], int("".join(map(str, checksum[1:])), 2)]

    def _frame(self, payload, sf, cr, header=(0, 0, 0, 0, 0), reduced=False):
        """Payload -> data symbols of the first block and of the others (blocks x 4), with a CRC"""
        n_bits = sf - 2 if reduced else sf
        whitening, state = [], 0xFF
        for _ in payload:
            whitening.append(state)
            state = (state << 1 | bin(state & 0b10111000).count("1") & 1) & 0xFF
        crc = 0
        for byte in payload[:-2]:
            crc ^= byte << 8
            for _ in range(8):
                crc = (crc << 1 ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
        crc ^= payload[-1] | (payload[-2] << 8 if len(payload) > 1 else 0)
        data = [a ^ b for a, b in zip(payload, whitening)] + [crc & 0xFF, crc >> 8]
        nibbles = list(header) + [n for byte in data for n in (byte & 0xF, byte >> 4)]
        nibbles += [0] * (-(len(nibbles) - (sf - 2)) % n_bits)
        bits = np.array(nibbles)[:, None] >> np.arange(4) & 1  # bit i of nibble c is bit c of symbol i
        first, rest = bits[:sf - 2], bits[sf - 2:].reshape(-1, n_bits, 4)
        return (first << np.arange(sf - 2)[:, None]).sum(axis=0)[None], (rest << np.arange(n_bits)[:, None]).sum(axis=1)

    def _decode_frame(self, first, samples, sf, cr, pay_len, crc=1):
        """Data symbols of the first block, samples of the others -> their data symbols after fft_demod ... hamming_dec"""
        head = self._modulate(encode(first, 4, sf - 2), sf, True)
        tags = [frame_info_tag(0, is_header=True, sf=sf, cfo_int=0, cfo_frac=0.0, legacy_sf56=True),
                frame_info_tag(8 << sf, is_header=False, err=0, cr=cr, pay_len=pay_len, crc=crc,
                               symb_numb=8 + len(samples), ldro=False)]
        src = blocks.vector_source_c(np.concatenate([head, samples]).ravel().astype(np.complex64).tolist(), False, 1, tags)
        sink = blocks.vector_sink_b()
        tb = gr.top_block()
        tb.connect(src, lora_sdr.fft_demod(True, True), lora_sdr.gray_mapping(True), lora_sdr.deinterleaver(True),
                   lora_sdr.hamming_dec(True), sink)
        tb.run()
        nibbles = np.array(sink.data())[sf - 2:].reshape(-1, sf)
        return ((nibbles[:, :, None] >> np.arange(4) & 1) << np.arange(sf)[None, :, None]).sum(axis=1)

    def _add_other_blocks(self, samples, sent, cr, others, rng, sf=7, noise=0.05):
        """Add other valid blocks, given by their data symbols and amplitude, where they differ from the sent ones.
        They alternate between a bit stronger and a bit weaker: a block with the best value in every symbol is taken
        without looking for others. In the metrics, a difference counts more at a higher spreading factor."""
        change = 0.03 * 2 ** ((7 - sf) / 2)
        for data, amplitude in others:
            values = encode(data, cr, sf)
            different = np.flatnonzero(values != encode(sent, cr, sf))
            amplitudes = amplitude * np.where(np.arange(len(different)) % 2, 1 - change, 1 + change)
            samples[different] += amplitudes[:, None] * self._modulate(values, sf, False)[different]
        return samples + noise * (rng.standard_normal(samples.shape) + 1j * rng.standard_normal(samples.shape))

    def test_008_second_attempt_with_the_crc(self):
        """In one block of the frame, another valid block is a little stronger than the sent one. The CRC finds it."""
        rng = np.random.default_rng(8)
        payload = rng.integers(0, 256, 30).tolist()
        for cr in 1, 2, 3, 4:
            first, sent = self._frame(payload, 7, cr)
            for block in range(len(sent) - 2):  # the last two contain the CRC
                with self.subTest(cr=cr, block=block):
                    other = sent.copy()
                    other[block, rng.integers(4)] ^= rng.integers(1, 128)
                    samples = self._modulate(encode(sent, cr, 7), 7, False)
                    samples = self._add_other_blocks(samples, sent, cr, [(other, 1.01)], rng)
                    np.testing.assert_array_equal(self._decode_frame(first, samples, 7, cr, len(payload), crc=0), other)
                    np.testing.assert_array_equal(self._decode_frame(first, samples, 7, cr, len(payload)), sent)

    def test_009_two_blocks_fit_the_crc(self):
        """The same change in the last byte and in the CRC isn't noticed. With two such blocks, neither is chosen."""
        rng = np.random.default_rng(9)
        payload = rng.integers(0, 256, 23).tolist()  # its last byte and the first one of the CRC are in one block
        first, sent = self._frame(payload, 7, 1)
        block, nibble = divmod(2 * (len(payload) - 1), 7)
        self.assertLess(nibble + 2, 7)
        strongest, same_crc = sent.copy(), sent.copy()
        strongest[block, 0] ^= 1 << nibble
        same_crc[block, 0] ^= 0b101 << nibble
        for amplitude, expected in (0, sent), (1, strongest):
            with self.subTest(amplitude=amplitude):
                samples = self._modulate(encode(sent, 1, 7), 7, False)
                samples = self._add_other_blocks(samples, sent, 1, [(strongest, 1.01), (same_crc, amplitude)], rng)
                np.testing.assert_array_equal(self._decode_frame(first, samples, 7, 1, len(payload)), expected)

    def test_010_payload_lengths_with_crc(self):
        """The payload is held until its end. Afterwards, everything comes out, also when it needs several calls."""
        rng = np.random.default_rng(10)
        for sf, cr in (5, 4), (7, 1), (12, 2):
            for pay_len in 1, 2, 3, 40, 255:
                with self.subTest(sf=sf, cr=cr, pay_len=pay_len):
                    first, sent = self._frame(rng.integers(0, 256, pay_len).tolist(), sf, cr)
                    samples = self._modulate(encode(sent, cr, sf), sf, False)
                    np.testing.assert_array_equal(self._decode_frame(first, samples, sf, cr, pay_len), sent)

    def _other_block(self, sent, sf, cr, rng):
        """One data symbol of a block changed, but without two values next to each other in any symbol. The receiver leaves
        out the bins next to the peak when it estimates the noise."""
        while True:
            other = sent.copy()
            other[rng.integers(4)] ^= rng.integers(1, 1 << sf)
            distance = np.abs(encode(other[None], cr, sf) - encode(sent[None], cr, sf))
            if not np.any(np.isin(distance, (1, (1 << sf) - 1))):
                return other

    def _receive_frames(self, frames, sf, cr, reduced=False):
        """Frames with an explicit header: payload length, data symbols of the first block, samples of the others ->
        payloads and their frame_info after crc_verif"""
        samples, tags, offset = [], [], 0
        for pay_len, first, symbols in frames:
            head = self._modulate(encode(first, 4, sf - 2), sf, True)
            tags += [frame_info_tag(offset, is_header=True, sf=sf, cfo_int=0, cfo_frac=0.0, legacy_sf56=False),
                     frame_info_tag(offset + (8 << sf), is_header=False, err=0, cr=cr, pay_len=pay_len, crc=1,
                                    symb_numb=8 + len(symbols), ldro=reduced)]
            samples += [head.ravel(), symbols.ravel()]
            offset += head.size + symbols.size
        src = blocks.vector_source_c(np.concatenate(samples).astype(np.complex64), False, 1, tags)
        sink, tb = blocks.vector_sink_b(), gr.top_block()
        tb.connect(src, lora_sdr.fft_demod(True, True), lora_sdr.gray_mapping(True), lora_sdr.deinterleaver(True),
                   lora_sdr.hamming_dec(True), lora_sdr.header_decoder(False, cr, 0, True, 0, False),
                   lora_sdr.dewhitening(), lora_sdr.crc_verif(0, False), sink)
        tb.run()
        info = [pmt.to_python(tag.value) for tag in sink.tags()]
        data = list(sink.data())
        return [(data[tag.offset:tag.offset + i["pay_len"]], i) for tag, i in zip(sink.tags(), info)]

    def test_011_mark_of_corrected_frames(self):
        """The frame_info tag after crc_verif tells which frames had a wrong CRC before the second attempt."""
        rng = np.random.default_rng(11)
        # Number of blocks where another one is a little stronger: only one can be replaced. The frames next to a
        # corrected one aren't marked.
        n_wrong = 0, 1, 1, 0, 2, 1, 0
        for sf in 7, 8, 9, 10:  # the payload in the second block starts at another nibble each time
            for cr in 1, 4:
                frames, expected = [], []
                for i, n in enumerate(n_wrong):
                    payload = rng.integers(0, 256, 25 + i).tolist()
                    first, sent = self._frame(payload, sf, cr, self._header(len(payload), cr))
                    other = sent.copy()
                    for block in range(n):
                        other[block] = self._other_block(sent[block], sf, cr, rng)
                    symbols = self._modulate(encode(sent, cr, sf), sf, False)
                    symbols = self._add_other_blocks(symbols, sent, cr, [(other, 1 + 0.01 * 2 ** ((7 - sf) / 2))], rng, sf, 0.01)
                    frames.append((len(payload), first, symbols))
                    expected.append((len(payload), n < 2, n == 1))
                with self.subTest(sf=sf, cr=cr):
                    self.assertEqual([(i["pay_len"], i["crc_valid"], i["crc_corrected"])
                                      for _, i in self._receive_frames(frames, sf, cr)], expected)

    def _frames_in_noise(self, sf, cr, reduced, snr_db, n_frames, pay_len=16, amplitude=1):
        """Numbers of frames with a valid CRC: right without and with the second attempt, wrong"""
        rng = np.random.default_rng(sf)
        payloads = rng.integers(0, 256, (n_frames, pay_len)).tolist()
        frames = []
        for payload in payloads:
            first, sent = self._frame(payload, sf, cr, self._header(pay_len, cr), reduced)
            symbols = amplitude * self._modulate(encode(sent, cr, sf - 2 if reduced else sf), sf, reduced)
            noise = rng.standard_normal(symbols.shape) + 1j * rng.standard_normal(symbols.shape)
            frames.append((pay_len, first, symbols + noise * np.sqrt(10 ** (-snr_db / 10) / 2)))
        received = self._receive_frames(frames, sf, cr, reduced)
        self.assertEqual(len(received), n_frames)
        valid = [(data == payload, info["crc_corrected"]) for payload, (data, info) in zip(payloads, received) if info["crc_valid"]]
        return valid.count((True, False)), valid.count((True, True)), len([1 for right, _ in valid if not right])

    def test_012_second_attempt_in_noise(self):
        """At a high spreading factor, many other blocks are almost as good as the right one. At reduced rate, it can also be
        found at another offset than the best block."""
        for sf, cr, reduced, snr, n_frames, n_corrected in ((8, 1, False, -14, 800, 145), (10, 1, False, -19.5, 400, 58), (9, 1, True, -17.5, 600, 121)):
            with self.subTest(sf=sf, cr=cr, reduced=reduced):
                _, corrected, wrong = self._frames_in_noise(sf, cr, reduced, snr, n_frames)
                self.assertGreaterEqual(corrected, n_corrected)
                self.assertLessEqual(wrong, 4)

    def test_013_no_frames_from_noise(self):
        """The payload is missing. In noise so many blocks are about equally good that some fit the CRC by accident."""
        for sf, reduced, n_frames in (7, False, 1500), (9, True, 400):
            with self.subTest(sf=sf, reduced=reduced):
                self.assertEqual(self._frames_in_noise(sf, 1, reduced, 0, n_frames, amplitude=0), (0, 0, 0))


if __name__ == "__main__":
    gr_unittest.run(qa_block_decoding)
