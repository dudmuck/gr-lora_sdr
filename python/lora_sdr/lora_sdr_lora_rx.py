# -*- coding: utf-8 -*-

#
# SPDX-License-Identifier: GPL-3.0
#
# GNU Radio Python Flow Graph
# Title: lora_sdr_lora_rx
# Author: Tapparel Joachim  @EPFL,TCL
# GNU Radio version: 3.10.3.0

from gnuradio import gr
from gnuradio.filter import firdes
from gnuradio.fft import window
import mmap
import sys
import signal
from . import lora_sdr_python as lora_sdr

class lora_sdr_lora_rx(gr.hier_block2):
    """Complete LoRa receiver.

    channel_filter removes noise and other signals beside the channel. The receiver only uses every (samp_rate / bw)-th
    sample, so without a filter, all of that ends up in the channel. Two filters are used: a fixed one around the channel
    to find a frame, and then a narrower one around the carrier of the frame, which can be beside the middle of the channel.
    Don't filter the input to the channel yourself in this case. It has no effect when samp_rate is bw. The last frame of a
    recording needs up to 70 chips after its end, which the filters hold back.

    unfiltered_input adds a second input, for several receivers behind one block channel_filter: the first input is its
    filtered signal, the second one its unfiltered signal. Each receiver then has a narrow filter of its own around the
    carrier, as with channel_filter.

    carrier_search has an effect only with channel_filter or unfiltered_input: when the end of a preamble can't be
    recognized clearly behind the fixed filter, it is searched with filters around other carriers, too. This finds more weak
    frames beside the middle of the channel, but needs more computing time.

    input_delay is the delay of a filter in front of this block in samples, for unfiltered_input. The position end_sample is
    then the one in front of that filter. It has no influence on end_time, because the block channel_filter moves the rx_time
    tags with the signal. channel_filter needs no such value.

    The message port pdu gives the payload with a dictionary that tells the parameters of the frame, and when and how it was
    received, see lora_sdr_lora_rx_multi_sf. The tags of the output contain the same. The message port out gives the payload
    alone, as a symbol. Don't connect it in a program that runs for weeks, because GNU Radio never forgets a symbol.
    """

    def __init__(self, center_freq=868100000, bw=125000, cr=1, has_crc=True, impl_head=False, pay_len=255, samp_rate=250000, sf=7,sync_word=[0x12], soft_decoding=False, ldro_mode=2, print_rx=[True,True], legacy_sf56=False, invert_iq=False, channel_filter=False, unfiltered_input=False, carrier_search=True, input_delay=0):
        gr.hier_block2.__init__(
            self, "lora_sdr_lora_rx",
                gr.io_signature(1 + unfiltered_input, 1 + unfiltered_input, gr.sizeof_gr_complex*1),
                gr.io_signature(1, 1, gr.sizeof_char*1),
        )
        self.message_port_register_hier_out("out")
        self.message_port_register_hier_out("pdu")


        ##################################################
        # Parameters
        ##################################################
        self.bw = bw
        self.cr = cr
        self.has_crc = has_crc
        self.impl_head = impl_head
        self.pay_len = pay_len
        self.samp_rate = samp_rate
        self.sf = sf
        self.soft_decoding = soft_decoding
        self.print_header = print_rx[0]
        self.print_payload = print_rx[1]
        self.center_freq = center_freq
        self.sync_word = sync_word
        self.legacy_sf56 = legacy_sf56
        self.invert_iq = invert_iq
        self.channel_filter = channel_filter
        self.carrier_search = carrier_search
        if channel_filter and unfiltered_input:
            raise ValueError("unfiltered_input is for a signal that is filtered already, so channel_filter has to be off")
        channel_filter = channel_filter and samp_rate > bw
        if channel_filter:
            # A wide transition loses less of the signal than a steep one when the carrier is off. What is left of a strong
            # signal in the next channel can look like a preamble when it is above the noise. The Blackman window makes it
            # weaker than the usual Hamming window, by 22 dB at a distance of 1.2 bw.
            taps = firdes.low_pass(1, samp_rate, 0.5 * bw, 0.2 * bw, window.WIN_BLACKMAN)
            input_delay += len(taps) // 2
        if legacy_sf56 and sf < 7 and (not impl_head or cr > 4):
            raise ValueError("legacy_sf56 needs an implicit header and a coding rate of 0 to 4 at SF5 and SF6")


        ##################################################
        # Blocks
        ##################################################
        self.lora_sdr_header_decoder_0 = lora_sdr.header_decoder(impl_head, cr, pay_len, has_crc,ldro_mode ,self.print_header)
        self.lora_sdr_hamming_dec_0 = lora_sdr.hamming_dec(soft_decoding)
        self.lora_sdr_gray_mapping_0 = lora_sdr.gray_mapping(soft_decoding)
        self.lora_sdr_frame_sync_0 = lora_sdr.frame_sync(center_freq, bw, sf, impl_head, sync_word,int(samp_rate/bw),8, legacy_sf56, invert_iq, carrier_search, input_delay)
        self.lora_sdr_fft_demod_0 = lora_sdr.fft_demod( soft_decoding, True)
        self.lora_sdr_dewhitening_0 = lora_sdr.dewhitening()
        self.lora_sdr_deinterleaver_0 = lora_sdr.deinterleaver(soft_decoding)
        self.lora_sdr_crc_verif_0 = lora_sdr.crc_verif( self.print_payload, False)

        # GNU Radio keeps a tag until one more buffer has been read after it. A frame has only some dozens of the small items
        # between these blocks, so that would be the tags of thousands of frames. One page has room for the longest frame.
        for block in (self.lora_sdr_fft_demod_0, self.lora_sdr_gray_mapping_0, self.lora_sdr_deinterleaver_0,
                      self.lora_sdr_hamming_dec_0, self.lora_sdr_header_decoder_0, self.lora_sdr_dewhitening_0):
            item_size = block.output_signature().sizeof_stream_item(0)
            if item_size <= 2:  # the soft decisions of one symbol or codeword are much larger
                block.set_max_output_buffer(mmap.ALLOCATIONGRANULARITY // item_size)


        ##################################################
        # Connections
        ##################################################
        self.msg_connect((self.lora_sdr_crc_verif_0, 'msg'), (self, 'out'))
        self.msg_connect((self.lora_sdr_crc_verif_0, 'pdu'), (self, 'pdu'))
        self.msg_connect((self.lora_sdr_header_decoder_0, 'frame_info'), (self.lora_sdr_frame_sync_0, 'frame_info'))
        self.connect((self.lora_sdr_crc_verif_0, 0), (self, 0))
        self.connect((self.lora_sdr_deinterleaver_0, 0), (self.lora_sdr_hamming_dec_0, 0))
        self.connect((self.lora_sdr_dewhitening_0, 0), (self.lora_sdr_crc_verif_0, 0))
        self.connect((self.lora_sdr_fft_demod_0, 0), (self.lora_sdr_gray_mapping_0, 0))
        self.connect((self.lora_sdr_frame_sync_0, 0), (self.lora_sdr_fft_demod_0, 0))
        self.connect((self.lora_sdr_gray_mapping_0, 0), (self.lora_sdr_deinterleaver_0, 0))
        self.connect((self.lora_sdr_hamming_dec_0, 0), (self.lora_sdr_header_decoder_0, 0))
        self.connect((self.lora_sdr_header_decoder_0, 0), (self.lora_sdr_dewhitening_0, 0))
        if channel_filter:
            self.channel_filter_0 = lora_sdr.channel_filter(taps)
            self.connect((self, 0), (self.channel_filter_0, 0))
            for port in 0, 1:
                # frame_sync needs a whole symbol at a time, and a new_frame tag can select any spreading factor
                self.channel_filter_0.set_min_output_buffer(port, 2 * int(samp_rate / bw) * ((1 << 12) + 2))
                self.connect((self.channel_filter_0, port), (self.lora_sdr_frame_sync_0, port))
        else:
            self.connect((self, 0), (self.lora_sdr_frame_sync_0, 0))
            if unfiltered_input:
                self.connect((self, 1), (self.lora_sdr_frame_sync_0, 1))


    def get_bw(self):
        return self.bw

    def set_bw(self, bw):
        self.bw = bw

    def get_cr(self):
        return self.cr

    def set_cr(self, cr):
        self.cr = cr

    def get_has_crc(self):
        return self.has_crc

    def set_has_crc(self, has_crc):
        self.has_crc = has_crc

    def get_impl_head(self):
        return self.impl_head

    def set_impl_head(self, impl_head):
        self.impl_head = impl_head

    def get_pay_len(self):
        return self.pay_len

    def set_pay_len(self, pay_len):
        self.pay_len = pay_len

    def get_samp_rate(self):
        return self.samp_rate

    def set_samp_rate(self, samp_rate):
        self.samp_rate = samp_rate

    def get_sf(self):
        return self.sf

    def set_sf(self, sf):
        self.sf = sf

    def get_soft_decoding(self):
        return self.soft_decoding

    def set_soft_decoding(self, soft_decoding):
        self.soft_decoding = soft_decoding

