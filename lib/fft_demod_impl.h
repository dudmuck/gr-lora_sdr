
#ifndef INCLUDED_LORA_SDR_FFT_DEMOD_IMPL_H
#define INCLUDED_LORA_SDR_FFT_DEMOD_IMPL_H
// #define GRLORA_DEBUG
// #define GRLORA_MEASUREMENTS
//#define GRLORA_SNR_MEASUREMENTS_SAVE
//#define GRLORA_BESSEL_MEASUREMENTS_SAVE
//#define GRLORA_LLR_MEASUREMENTS_SAVE

#include <gnuradio/lora_sdr/fft_demod.h>
#include <array>
#include <cstdlib>
#include <iostream>
#include <fstream>
#include <memory>
#include <volk/volk.h>
#include <gnuradio/io_signature.h>
#include <gnuradio/lora_sdr/utilities.h>
#include "block_decoder.h"
#include "crc_correction.h"
#include "kiss_fft.h"
#include "pulse_finder.h"
#include <gnuradio/lora_sdr/fft_demod.h>

namespace gr {
  namespace lora_sdr {

    class fft_demod_impl : public fft_demod
    {
    private:
      uint8_t m_sf;           ///< Spreading factor
      uint8_t m_cr;           ///< Coding rate
      bool m_soft_decoding;   ///< Hard/Soft decoding
      bool max_log_approx;     ///< use Max-log approximation in LLR formula
      bool m_new_frame;       ///< To be notify when receive a new frame to estimate SNR
      bool m_ldro; ///< use low datarate optimisation
      bool m_header_reduced_rate = true; ///< the first block is reduced rate
      unsigned int m_symb_numb; ///< number of symbols in the frame
      unsigned int m_symb_cnt; ///< number of symbol already output in current frame

      double m_Ps_est = 0;   // Signal Power estimation updated at each rx symbol
      double m_Pn_est = 0;   // Signal Power estimation updated at each rx symbo

      uint32_t m_samples_per_symbol;  ///< Number of samples received per lora symbols
      uint32_t m_items_required = 1u << MIN_SF; ///< Input for the next call: a frame with a lower SF can start there
      int CFOint; ///< integer part of the CFO

      // variable used to perform the FFT demodulation
      std::vector<gr_complex> m_upchirp;   ///< Reference upchirp
      std::vector<gr_complex> m_downchirp; ///< Reference downchirp
      std::vector<gr_complex> m_dechirped; ///< Dechirped symbol
      pulse_finder m_pulse_finder;         ///< for the pulses in m_dechirped
      std::vector<gr_complex> m_fft;       ///< Result of the FFT
      std::vector<float> m_fft_mag_sq;     ///< Magnitude squared of m_fft
      std::vector<gr_complex> m_half_chip; ///< Phase between two bins after a shift by half a chip, for each value at reduced rate
      std::unique_ptr<kiss_fft_state, decltype(&std::free)> m_fft_plan{nullptr, &std::free}; ///< for m_samples_per_symbol

      std::vector<uint16_t> output;   ///< Stores the value to be outputted once a full bloc has been received
      std::vector< std::vector<LLR> > LLRs_block; ///< Stores the LLRs to be outputted once a full bloc has been received
      block_decoder::block_metrics m_metrics_block; ///< Stores the metrics of all symbol values until a full bloc has been received, see block_decoder
      std::vector<float> m_noise_block; ///< Noise amplitude in the symbols of the block
      std::vector<float> m_peak_block; ///< Highest metric in the symbols of the block

      /// At reduced rate, a symbol can be anywhere between the first and the last of its four bins: steps of half a
      /// bin for an offset in frequency, and the three offsets between two bins also for one in time
      static constexpr int N_FREQ_OFFSETS = 7, N_OFFSETS = N_FREQ_OFFSETS + 3;
      /// Used instead of m_metrics_block at reduced rate: metrics for each offset [offset][symbol][value]
      std::array<block_decoder::block_metrics, N_OFFSETS> m_offset_metrics;
      block_decoder m_block_decoder;   ///< Decodes the blocks when soft decoding
      crc_correction m_correction{m_block_decoder};  ///< Holds the blocks after the first one until the frame is complete
      bool m_hold_payload = false;     ///< The current frame goes through m_correction
      tag_t m_payload_tag;             ///< frame_info tag of the payload, held together with it
      std::vector<uint32_t> m_first_block; ///< Values of the symbols of the first block
      int m_header_nibbles = 0;        ///< Length of the header in the first block
      size_t m_n_output = 0;           ///< Symbols of LLRs_block already written, when they don't fit at once
      bool is_header;                  ///< Indicate that the first block hasn't been fully received
      uint32_t block_size;            ///< The number of lora symbol in one block
      bool m_reduced_rate = false;    ///< The current symbol carries sf - 2 bits
      bool m_li_block = false;        ///< Receiving a long interleaving block
      li_layout m_li;                 ///< Layout of the long interleaving block
      uint32_t m_li_symb_cnt = 0;     ///< Symbols of the long interleaving block received
     
      #ifdef GRLORA_MEASUREMENTS
      std::ofstream energy_file;
      #endif
      #ifdef GRLORA_DEBUG
      std::ofstream idx_file;
      #endif
      #ifdef GRLORA_SNR_MEASUREMENTS_SAVE
      std::ofstream SNRestim_file;
      #endif
      #ifdef GRLORA_BESSEL_MEASUREMENTS_SAVE
      std::ofstream bessel_file;
      #endif

      /**
       *  \brief  Recover the lora symbol value using argmax of the dechirped symbol FFT.
       *
       *  \param  samples
       *          The pointer to the symbol beginning.
       */
      uint16_t get_symbol_val(const gr_complex *samples);

      /**
       *  \brief  Symbol value (before Gray mapping) for an FFT bin.
       *
       *  Values are sent on bin value + 1, or 4 * value + 1 at reduced rate. There, the bins
       *  4 * value to 4 * value + 3 are taken, to tolerate a drift in both directions.
       */
      uint32_t bin_to_symbol(uint32_t bin) const
      {
        return m_reduced_rate ? bin / 4 : mod((long)bin - 1, 1 << m_sf);
      }

      /**
       * @brief Set spreading factor and init vector sizes accordingly
       * 
       */
      void set_sf(int sf);

      /**
       *  \brief  Reset the block variables when a new lora packet needs to be decoded.
       */
      void new_frame_handler(int cfo_int);

      /**
       *  \brief  Handles the reception of the coding rate received by the header_decoder block.
       */
      void header_cr_handler(pmt::pmt_t cr);

      /**
       *  \brief  Compute the FFT of a dechirped symbol and fill m_dechirped, m_fft and m_fft_mag_sq
       */
      void compute_fft_mag(const gr_complex *samples);

      /**
       *  \brief  Compute the Log-Likelihood Ratios of the SF nbr of bits
       */
      std::vector<LLR> get_LLRs(const gr_complex *samples);

      /**
       *  \brief  Add a symbol to the block. The metric of a value is the magnitude of its FFT bin, relative to the
       *  noise in this symbol. At reduced rate, there is one metric for each offset.
       */
      void add_metrics(const gr_complex *samples);

      /**
       *  \brief  Decode the block and clear it. While the payload is held, it is also added to m_correction.
       *  Returns the values of its symbols.
       */
      std::vector<uint32_t> decode_block();

      /**
       *  \brief  Add a decoded block to LLRs_block, in the format of get_LLRs(). It contains the decision, +1 or -1
       *  for every bit. The Hamming decoder doesn't change it, all code words are valid.
       */
      void add_decisions(const std::vector<uint32_t> &block, uint32_t n_bits);

      /// Forget the symbols of the block
      void clear_block();

     public:
      fft_demod_impl( bool soft_decoding, bool max_log_approx);
      ~fft_demod_impl();

      // Where all the action really happens
      void forecast (int noutput_items, gr_vector_int &ninput_items_required);

      int general_work(int noutput_items,
           gr_vector_int &ninput_items,
           gr_vector_const_void_star &input_items,
           gr_vector_void_star &output_items);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_FFT_DEMOD_IMPL_H */
