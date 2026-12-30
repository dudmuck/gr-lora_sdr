
#ifndef INCLUDED_LORA_SDR_FRAME_SYNC_IMPL_H
#define INCLUDED_LORA_SDR_FRAME_SYNC_IMPL_H
// #define GRLORA_DEBUG
// #define PRINT_INFO

#include <gnuradio/lora_sdr/frame_sync.h>
#include <gnuradio/fft/fft.h>
#include <iostream>
#include <fstream>
#include <map>
#include <memory>
#include <volk/volk.h>
#include <gnuradio/lora_sdr/utilities.h>
#include "sync_pattern.h"
#include "centred_filter.h"
#include "pulse_finder.h"
#include <gnuradio/io_signature.h>
extern "C"
{
#include "kiss_fft.h"
}

namespace gr
{
  namespace lora_sdr
  {

    class frame_sync_impl : public frame_sync
    {
    private:
      enum DecoderState
      {
        DETECT,
        SYNC,
        SFO_COMPENSATION,
        STOP
      };
      enum SyncState
      {
        NET_ID1,
        NET_ID2,
        DOWNCHIRP1,
        DOWNCHIRP2,
        QUARTER_DOWN
      };
      static constexpr int MAX_WINDOWS_PER_CALL = 16; ///< in the search for a preamble. The rest is for the next call, so that the block before gets space.
      static constexpr float MIN_COHERENCE = 0.9f; ///< of the upchirps, to use them in refine_frac_offsets()
      static constexpr int MAX_DRIFT = 25;         ///< highest carrier drift there, in 1/100 bin per symbol
      static constexpr double FALSE_SUM_RATE = 2e-4; ///< false peaks that common_peak() finds in noise, per window
      static constexpr float MAX_POWER_BESIDE_PEAK = 0.25f; ///< of an upchirp in the search for a preamble, relative to the peak
      static constexpr float MIN_NET_ID_POWER = 0.3f; ///< of each one, relative to the upchirps, for find_disturbed_net_ids()
      static constexpr float MAX_NET_ID_POWER = 2;    ///< of one of another sync word there, relative to the strongest upchirp
      static constexpr float MIN_NET_ID_SUM = 8;      ///< of both together, relative to the mean of the bins. Seldom reached by noise.
      static constexpr int MAX_FITTED_UPCHIRPS = 8;       ///< in fits_other_sync_word(), the last ones
      static constexpr float MIN_OTHER_POWER = 0.25f;     ///< of a network identifier there, relative to the expected one
      static constexpr float CLEAR_OTHER_POWER = 6;       ///< ditto, so that nearly nothing is left of the expected one
      static constexpr float MAX_CLEAR_OTHER_POWER = 4;   ///< of such a one, relative to the strongest upchirp, instead of MAX_NET_ID_POWER
      static constexpr float MIN_FITTED_LEVEL = 1.5f;     ///< amplitude of the upchirps there, relative to the noise
      static constexpr float MIN_OTHER_ENERGY_GAIN = 1;   ///< of another sync word there, relative to the noise
      static constexpr int N_CARRIERS = 5;                ///< in search_carriers(), from -1/4 to 1/4 of the bandwidth
      static constexpr float MIN_CARRIER_STRENGTH = 0.7f; ///< of m_pattern, to search them
      static constexpr float MAX_MIDDLE_CARRIER = 1 / 16.0f; ///< of the bandwidth, where the result of m_pattern is good enough
      static constexpr float MIN_SYNC_POWER = 0.1f;   ///< of the network identifiers and downchirps, relative to the upchirps
      static constexpr float MIN_SYNC_PEAK = 4;       ///< of each one, relative to the mean of the bins, to accept a lower power
      static constexpr float MIN_SYNC_PEAK_RATIO = 0.2f; ///< this part of the highest peak of the upchirps is enough, too
      uint8_t m_state;                    ///< Current state of the synchronization
      uint32_t m_center_freq;             ///< RF center frequency
      uint32_t m_bw;                      ///< Bandwidth
      uint32_t m_samp_rate;               ///< Sampling rate
      uint8_t m_sf;                       ///< Spreading factor
      uint8_t m_cr;                       ///< Coding rate
      uint32_t m_pay_len;                 ///< payload length
      uint8_t m_has_crc;                  ///< CRC presence
      uint8_t m_invalid_header;           ///< invalid header checksum
      bool m_impl_head;                   ///< use implicit header mode
      uint8_t m_os_factor;                ///< oversampling factor
      std::vector<uint16_t> m_sync_word_param; ///< sync word parameter, either the sync word or the values of its two symbols
      std::vector<uint16_t> m_sync_words; ///< vector containing the two sync words (network identifiers)
      bool m_check_sync_words[2];         ///< whether to compare the received network identifiers with m_sync_words
      bool m_ldro;                        ///< use of low datarate optimisation mode

      uint8_t m_n_up_req;            ///< number of consecutive upchirps required to trigger a detection

      uint32_t m_number_of_bins;     ///< Number of bins in each lora Symbol
      uint32_t m_samples_per_symbol; ///< Number of samples received per lora symbols
      uint32_t m_symb_numb;          ///<number of payload lora symbols
      bool m_received_head;          ///< indicate that the header has be decoded and received by this block
      double m_input_delay;          ///< delay of a filter in front of this block, in samples
      bool m_has_time = false;       ///< whether there was an rx_time tag, with the next three values
      uint64_t m_time_offset = 0;    ///< sample of the last one
      uint64_t m_time_seconds = 0;   ///< time of this sample, whole seconds
      double m_time_fraction = 0;    ///< the rest of it
      double m_upchirp_offset = 0;   ///< what refine_frac_offsets() found to be left of CFO and STO together in its upchirps, in bins
      double m_noise_est;            ///< estimate of the noise

      std::vector<gr_complex> in_down;     ///< downsampled input
      std::vector<gr_complex> m_downchirp; ///< Reference downchirp
      std::vector<gr_complex> m_upchirp;   ///< Reference upchirp

      unsigned int frame_cnt;      ///< Number of frame received
      int32_t symbol_cnt;  ///< Number of symbols already received
      int32_t bin_idx;     ///< value of previous lora symbol
      int32_t bin_idx_new; ///< value of newly demodulated symbol

      uint16_t m_preamb_len; ///< Number of consecutive upchirps in preamble
      uint8_t additional_upchirps; ///< indicate the number of additional upchirps found in preamble (in addition to the minimum required to trigger a detection)

      std::map<int, std::unique_ptr<gr::fft::fft_complex_fwd>> m_ffts; ///< for each spreading factor used so far, as making one writes to a file
      gr::fft::fft_complex_fwd *m_fft; ///< FFT of a symbol
      std::vector<float> m_power;      ///< power in each bin of the last one

      int items_to_consume; ///< Number of items to consume after each iteration of the general_work function

      int one_symbol_off; ///< indicate that we are offset by one symbol after the preamble 
      std::vector<gr_complex> additional_symbol_samp;  ///< save the value of the last 1.25 downchirp as it might contain the first payload symbol
      std::vector<gr_complex> preamble_raw;      ///<vector containing the preamble upchirps without any synchronization
      std::vector<gr_complex> preamble_raw_up;  ///<vector containing the upsampled preamble upchirps without any synchronization
      std::vector<gr_complex> downchirp_raw;    ///< vector containing the preamble downchirps without any synchronization
      std::vector<gr_complex> preamble_upchirps; ///<vector containing the preamble upchirps
      std::vector<gr_complex> net_id_samp;       ///< vector of the oversampled network identifier samples
      std::vector<int> net_ids;                  ///< values of the network identifiers received

      int up_symb_to_use;              ///< number of upchirp symbols to use for CFO and STO frac estimation
      int k_hat;                       ///< integer part of CFO+STO
      std::vector<int> preamb_up_vals; ///< value of the preamble upchirps
      int m_n_windows = 0;                ///< number of consecutive windows stored for the detection, m_n_up_req at most
      int m_oldest_window = 0;            ///< place of the first one in the buffers, the others follow and wrap at m_n_up_req
      std::vector<float> m_window_powers; ///< power of these windows in steps of half a bin, with a mean of 1 per window
      std::vector<gr_complex> m_downchirp_half; ///< reference downchirp for the steps between the bins
      float m_min_power_sum;              ///< sum of the powers in a bin that is a peak for common_peak()
      std::vector<float> m_down_powers;   ///< normalized power in each bin of the first downchirp
      float m_down_mean;                  ///< mean power of the bins of the first downchirp
      float m_downchirp_power;            ///< mean power of the two downchirps in the bin down_val
      float m_downchirp_peak;             ///< power of the weaker one there, relative to the mean of the bins

      float m_cfo_frac;                            ///< fractional part of CFO
      float m_cfo_frac_bernier;                    ///< fractional part of CFO using Berniers algo
      int m_cfo_int;                               ///< integer part of CFO
      float m_sto_frac;                            ///< fractional part of CFO
      float sfo_hat;                               ///< estimated sampling frequency offset
      float sfo_cum;                               ///< cumulation of the sfo
      bool cfo_frac_sto_frac_est;                  ///< indicate that the estimation of CFO_frac and STO_frac has been performed
      std::vector<gr_complex> CFO_frac_correc;     ///< cfo frac correction vector
      std::vector<gr_complex> CFO_SFO_frac_correc; ///< correction vector accounting for cfo and sfo

      std::vector<gr_complex> symb_corr; ///< symbol with CFO frac corrected
      int down_val;                      ///< value of the preamble downchirps
      int up_val;                        ///< value of a preamble upchirp once synchronized: 0, or up to 2 off with the error of the coarse STO and a drifting carrier
      int net_id_off;                    ///< offset of the network identifier

      // The end of the preamble is also searched independently of m_state. When it is found after the symbols were counted
      // wrong or the frame was rejected, the state goes back to what it should be.
      sync_pattern m_pattern;
      bool m_pattern_found = false; ///< the present frame has both network identifiers and downchirps
      struct
      {
        uint64_t next_window; ///< position of the next window, all of them are consecutive
        int k_hat;
        float sto_frac, cfo_frac;
        std::vector<gr_complex> cfo_frac_correc, upchirps; ///< CFO_frac_correc, and preamble_upchirps
        std::vector<gr_complex> samples; ///< preamble_raw_up up to the detection, and all windows of m_pattern
        std::vector<std::vector<float>> powers; ///< of the upchirps, for the start of the search
        std::vector<gr_complex> unfiltered;     ///< samples of the second input, from the detection on
        uint64_t unfiltered_end = 0;            ///< position after the last one
        bool carrier_found;                     ///< search_carriers() has found the end, with these downchirps
        int carrier_down_val;
      } m_pattern_state;               ///< what is needed to continue from the end of the pattern
      bool m_carrier_search;           ///< use search_carriers() when there is a second input
      bool m_use_carriers = false;     ///< both are true
      sync_pattern m_carrier_pattern;  ///< for search_carriers()
      centred_filter m_filter; ///< for the unfiltered input
      pulse_finder m_pulse_finder;       ///< for blank_pulses()
      std::vector<gr_complex> m_blanked; ///< input without the pulses
      bool m_should_log;   ///< indicate that the sync values should be logged
      // Long interleaving with implicit header: the parameters are needed at the start of a frame
      uint8_t m_li_cr = 0;          ///< coding rate, 0 when not used
      uint32_t m_li_pay_len = 0;    ///< payload length in bytes
      bool m_li_has_crc = false;    ///< payload CRC present
      uint8_t m_li_ldro_mode = 0;   ///< mode of the low datarate optimisation (0: off, 1: on, 2: auto)
      bool m_legacy_sf56;           ///< SX127x frame format at SF5 and SF6
      bool m_invert_iq;             ///< the input is mirrored. Everything after copying the input works on the mirrored one, also CFO and tags
      uint8_t m_fine_sync_left = 0; ///< fine-synchronisation symbols still to skip in this frame
      bool m_li_frame = false;      ///< the current frame is an implicit header frame with long interleaving
      float off_by_one_id; ///< Indicate that the network identifiers where off by one and corrected (float used as saved in a float32 bin file)
#ifdef GRLORA_DEBUG
      std::ofstream preamb_file;
#endif
      // std::ofstream start_off_file;
      // std::ofstream netid_file;
      int my_roundf(float number) const;
      
      /**
          *  \brief  Estimate the value of fractional part of the CFO using RCTSL and correct the received preamble accordingly
          *  \param  samples
          *          The pointer to the preamble beginning.(We might want to avoid the
          *          first symbol since it might be incomplete)
          */
      float estimate_CFO_frac(gr_complex *samples);
      /**
          *  \brief  (not used) Estimate the value of fractional part of the CFO using Berniers algorithm and correct the received preamble accordingly
          *  \param  samples
          *          The pointer to the preamble beginning.(We might want to avoid the
          *          first symbol since it might be incomplete)
          */
      float estimate_CFO_frac_Bernier(gr_complex *samples);
      /**
          *  \brief  Estimate the value of fractional part of the STO from m_consec_up and returns the estimated value
          * 
          **/
      float estimate_STO_frac();

      /**
          *  \brief  Estimate the fractional CFO and STO again with all the upchirps found. Another signal can disturb a few
          *          of them. When the carrier drifts, the CFO is the one at the end of the network identifiers. Keeps the
          *          first estimates when the upchirps don't fit to a constant or drifting carrier.
          *
          *  \param  upchirps
          *          The upchirps, corrected with the present offsets
          *  \param  n_upchirps
          *          Their number
          */
      void refine_frac_offsets(const gr_complex *upchirps, int n_upchirps);
      /**
          *  \brief  Prepare m_fft for the present spreading factor
          */
      void init_fft();

      /**
          *  \brief  Recover the lora symbol value using argmax of the dechirped symbol FFT. Returns -1 in case of an fft window containing no energy to handle noiseless simulations.
          *
          *  \param  samples
          *          The pointer to the symbol beginning.
          *  \param  ref_chirp
          *          The reference chirp to use to dechirp the lora symbol.
          */
      uint32_t get_symbol_val(const gr_complex *samples, const gr_complex *ref_chirp);

      /**
          *  \brief  A window that starts in the middle of an upchirp contains the halves of two. At some fractional offsets
          *          these cancel each other in the right bin, and the highest one is any of its two neighbours. Returns
          *          the bin in the middle in this case, otherwise the given one.
          *
          *  \param  peak
          *          The highest bin, or -1
          *  \param  power
          *          The power in steps of half a bin
          */
      int merge_split_peak(int peak, const float *power) const;

      /**
          *  \brief  Get the power of a symbol in each bin
          *
          *  \param  ref_chirp
          *          The reference chirp, as in get_symbol_val()
          */
      std::vector<float> symbol_powers(const gr_complex *samples, const gr_complex *ref_chirp);
      /**
          *  \brief  Set the size and the minimum for common_peak(). Drops the windows stored so far.
          */
      void init_window_powers();

      /**
          *  \brief  Store the present window in preamble_raw, preamble_raw_up and m_window_powers, which contain the last
          *          m_n_up_req consecutive windows. Uses in_down and the FFT of the last get_symbol_val(). Returns the power
          *          in steps of half a bin.
          *
          *  \param  samples
          *          The samples of the window before the decimation
          */
      const float *store_window(const gr_complex *samples);

      /**
          *  \brief  End the search: put the m_n_up_req windows in preamble_raw and preamble_raw_up in the order they came in,
          *          and begin with new ones after this.
          */
      void take_windows();

      /**
          *  \brief  Return the bin with a peak in the sum of the stored windows, or -1. It finds a preamble also when noise or
          *          another signal has the highest bin in some of the windows. The sums in the middle between two bins find
          *          a preamble whose frequency and time offsets put it there, where a bin only gets 40% of its power.
          */
      int common_peak() const;

      /**
          *  \brief  True when much of the power of the stored windows is beside a peak. An upchirp has nearly all of it in the peak.
          *          A strong signal on the channel below sends a short pulse in here whenever its frequency jumps back at the
          *          end of a chirp. With the same spreading factor, this is in the same bins of every window, like a preamble.
          */
      bool is_wide_peak(int bin) const;

      /**
          *  \brief  Get the power in each bin of the last get_symbol_val(), divided by their mean. Returns the mean.
          */
      float normalized_powers(float *power) const;

      /**
          *  \brief  Power in a bin of the last get_symbol_val()
          */
      float bin_power(int bin) const;

      /**
          *  \brief  Power of each preamble upchirp, sorted
          *
          *  \param  upchirps
          *          The upchirps after all corrections
          *  \param  n
          *          Their number
          *  \param  highest_peak
          *          Set to the highest power of one of them, relative to the mean of its bins
          */
      std::vector<float> upchirp_powers(const gr_complex *upchirps, int n, float &highest_peak);

      /**
          *  \brief  Both network identifiers have the same value, but shouldn't. These are the upchirps of a preamble that began
          *          after a false detection.
          */
      bool is_other_preamble() const;

      /**
          *  \brief  Look for the two expected network identifiers when they aren't the highest bins. Returns true when both are
          *          there, compared with the upchirps, with the noise and with the identifiers of other sync words.
          *
          *  \param  net_id_symbols
          *          The symbols of the two network identifiers, after all corrections
          *  \param  min_power
          *          The minimum for the power of each one
          *  \param  min_sum
          *          The minimum for both together, relative to the mean of the bins
          *  \param  upchirp_power
          *          Power of the strongest upchirp
          *  \param  offset
          *          Set to the distance of both from their expected values, -1 to 1
          */
      bool find_disturbed_net_ids(const gr_complex *net_id_symbols, float min_power, float min_sum, float upchirp_power, int &offset);

      /**
          *  \brief  Returns true when the network identifiers of another sync word fit better to the upchirps than the expected ones.
          *
          *  The phase of a transmitter changes evenly from one symbol to the next, or with a slow drift. So the upchirps tell
          *  which phase and amplitude the network identifiers have. Noise or another signal at the place of an identifier can
          *  be as strong, but seldom has the right phase, too.
          *
          *  \param  net_id_symbols
          *          The symbols of the two network identifiers, after all corrections
          *  \param  n_upchirps
          *          Number of upchirps in preamble_raw_up
          *  \param  offset
          *          Set to the distance of the upchirps from bin 0, -1 to 1. The network identifiers have the same.
          */
      bool fits_other_sync_word(const gr_complex *net_id_symbols, int n_upchirps, int &offset);

      /**
          *  \brief  Fill in_down with the samples of a symbol, one per chip, with the present time offset m_sto_frac.
          */
      void downsample(const gr_complex *samples);

      /**
          *  \brief  Add a window to the search for a preamble, with its samples in in_down as well. Returns the bin of the
          *          preamble that ends the search, or -1.
          */
      int detect_preamble(const gr_complex *samples);

      /**
          *  \brief  Number of the last windows that can belong to the same preamble as a new one. Another signal, like a
          *          frame with another spreading factor, can move the highest bin of an upchirp a little. The new window
          *          therefore has to be within one bin of the last one, or all of them within one bin of a common value.
          *
          *  \param  bin
          *          The highest bin of the new window, -1 without signal
          */
      int matching_windows(int bin) const;

      /**
          *  \brief  True for an upchirp of the preamble, up to two bins off when the carrier drifts. The first network
          *          identifier can be that close too. The offset of the last upchirp then helps to tell them apart.
          *
          *  \param  bin
          *          The highest bin of the window, -1 without signal
          */
      bool is_upchirp(int bin) const;

      /**
          *  \brief  True when the symbol after a wrong first network identifier shows that it was a preamble symbol: it is
          *          an upchirp again, or the right first network identifier, and not closer to the second one. Uses bin_idx
          *          for that symbol.
          */
      bool is_preamble_continued() const;

      /**
          *  \brief  True when the first network identifier is the same symbol as the preamble. It is zero after wrapping at
          *          2^sf, as with the sync word 0x42 at SF5.
          */
      bool is_first_net_id_upchirp() const { return m_check_sync_words[0] && m_sync_words[0] == 0; }

      /**
          *  \brief  True when the present symbol symb_corr is a downchirp rather than an upchirp with any value
          *
          *  @param  max_upchirp_power
          *          The highest power as an upchirp has to be below this many times the highest one as a downchirp
          */
      bool is_downchirp(float max_upchirp_power = 1);

      /**
          *  \brief  Number of network identifiers before the present symbol that were counted as additional upchirps, because
          *          they are the same symbol. The present symbol shows it: the second network identifier or a downchirp.
          */
      int net_ids_counted_as_upchirps();

      /**
          *  \brief  Count one more preamble symbol after the detection, and make room in preamble_raw_up after the third one
          */
      void count_additional_upchirp();

      /**
          *  \brief  Start the search with m_pattern, after the first estimation of the fractional offsets
          */
      void start_pattern();
      /**
          *  \brief  Add the present window to m_pattern. Returns true when it is the one after the two downchirps.
          *
          *  \param  samples
          *          The samples of the window
          */
      bool is_pattern_end(const gr_complex *samples);
      /**
          *  \brief  Set the bins and the sync word of m_pattern and m_carrier_pattern
          */
      void configure_patterns();
      /**
          *  \brief  Keep the samples of the second input that search_carriers() needs
          *
          *  \param  samples
          *          The second input
          *  \param  window
          *          Start of the last window with an upchirp, to begin after a detection. -1 to go on with the present window.
          */
      void store_unfiltered(const gr_complex *samples, int window = -1);
      /**
          *  \brief  Look for the end of the preamble in the unfiltered signal, with m_filter around several carriers. The
          *          filter of the first input cuts off a part of the signal when the carrier is beside the middle of the
          *          channel. This takes time, so it is only done when m_pattern comes near to its limit. Returns true when the
          *          window before the present one has the second downchirp.
          */
      bool search_carriers();
      /**
          *  \brief  Get samples from those of store_unfiltered(), with m_filter around a carrier
          *
          *  \param  out
          *          The output. Keeps its values where there are no stored samples.
          *  \param  n
          *          The number of samples
          *  \param  position
          *          Position of the first one in the input
          *  \param  step
          *          Samples of the input from one to the next
          *  \param  carrier
          *          Frequency of the carrier in bins
          */
      void filter_stored(gr_complex *out, int n, int64_t position, int step, double carrier);
      /**
          *  \brief  Set the state and the buffers as if all symbols of the preamble had been recognized
          */
      void resume_at_pattern_end();
      /**
          *  \brief  Correct the part of the time offset that is left after rounding it to samples (sfo_cum), with a cubic
          *          interpolation. Changes nothing without oversampling.
          *
          *  \param  symbol
          *          The decimated symbol. Samples next to the ends of the input keep their value.
          *  \param  samples
          *          The input it was taken from
          *  \param  n_samples
          *          The number of samples in the input
          */
      void interpolate_symbol(gr_complex *symbol, const gr_complex *samples, int n_samples) const;

      /**
          *  \brief  Get the samples of a symbol from the unfiltered input, with m_filter around the carrier of the frame and
          *          exactly at the time of the symbol
          *
          *  \param  symbol
          *          The output, one sample per chip
          *  \param  samples
          *          The unfiltered input, with history() - 1 samples before
          *  \param  n_samples
          *          The number of samples in the input
          */
      void filter_symbol(gr_complex *symbol, const gr_complex *samples, int n_samples);
      /**
          *  \brief  Position in preamble_raw_up of a window after the coarse synchronisation, 0 being the first one
          */
      uint32_t raw_up_index(int window) const;

      /**
          *  \brief  Determine the energy of a symbol.
          *
          *  \param  samples
          *          The complex symbol to analyse.
          *          length
          *          The number of LoRa symbols used for the estimation
          */
      float determine_energy(const gr_complex *samples, int length);

      /**
         *   \brief  Handle the reception of the explicit header information, received from the header_decoder block 
         */
      void frame_info_handler(pmt::pmt_t frame_info);

      /**
         *   \brief  Whether the current SF and bandwidth use the low datarate optimisation in the given mode
         */
      bool use_ldro(uint8_t ldro_mode) const;

      /**
         *   \brief  Returns the input until the end of the synchronization, with zeros instead of the pulses of a signal on the
         *          next channel. Contains all windows of this call, and the samples of the history before them.
         *
         *   \param  in
         *          The input, from the first window on
         *   \param  n_samples
         *          Number of samples there
         */
      const gr_complex *blank_pulses(const gr_complex *in, int n_samples);
      /**
         *   \brief  Copy input samples, mirrored with m_invert_iq
         */
      void copy_input(gr_complex *dst, const gr_complex *src, uint32_t n) const;

      /**
         *   \brief  SFO for a CFO of one bin, as both come from the same crystal. Mirroring the signal changes the sign
         *           of the CFO, but not of the SFO.
         */
      float sfo_per_cfo() const;

      /**
          *  \brief  Handles reception of the noise estimate
          */
      void noise_est_handler(pmt::pmt_t noise_est);
      /**
          *  \brief  Set new SF received in a tag (used for CRAN)
          */
      void set_sf(int sf);

      /**
          *  \brief  Set m_sync_words for the current SF
          */
      void set_sync_words();

      /**
          *  \brief  Signed distance from a symbol value to another one, which wrap at 2^sf
          */
      int symbol_distance(int from, int to) const;

      float determine_snr(const gr_complex *samples);

      /**
          *  \brief  Power of the preamble and SNR in the bandwidth of the signal. Call it after refine_frac_offsets().
          *
          *  \param  upchirps
          *          The upchirps with one sample per chip, without integer offsets
          *  \param  n_upchirps
          *          Their number
          *  \param  power
          *          The mean power of the signal alone, in dB. 0 for an amplitude of 1
          *  \param  snr
          *          The SNR in dB. Other signals count as noise.
          */
      void estimate_level(const gr_complex *upchirps, int n_upchirps, float &power, float &snr) const;

      /**
          *  \brief  Chips from the time of a frame that the synchronization has found to the real one: -1, 0 or 1
          *
          *  The integer carrier offset can be wrong by one bin, and the time by one chip in turn. The upchirps and the symbols
          *  stay in the same bin then, but the downchirps are two bins off.
          *
          *  \param  downchirp
          *          Position of the second downchirp in additional_symbol_samp, in samples
          *  \param  symbol_length
          *          Length of a symbol in samples
          */
      int whole_chip_error(double downchirp, double symbol_length) const;

      /**
          *  \brief  Keep the last rx_time tag of the next samples of the input
          */
      void read_time_tags(int n_samples);

      /**
          *  \brief  Add when and how a frame was received to its frame_info, see frame_sync.h
          *
          *  \param  first_symbol
          *          Position of the first symbol after the SFD and the fine-synchronisation symbols in the input, in samples
          */
      pmt::pmt_t add_reception_info(pmt::pmt_t frame_info, double first_symbol, float power, float snr) const;

    public:
      frame_sync_impl(uint32_t center_freq, uint32_t bandwidth, uint8_t sf, bool impl_head, std::vector<uint16_t> sync_word, uint8_t os_factor, uint16_t preamb_len, bool legacy_sf56, bool invert_iq, bool carrier_search, double input_delay);
      ~frame_sync_impl();

      // Where all the action really happens
      void forecast(int noutput_items, gr_vector_int &ninput_items_required);
      bool check_topology(int ninputs, int noutputs);

      int general_work(int noutput_items,
                       gr_vector_int &ninput_items,
                       gr_vector_const_void_star &input_items,
                       gr_vector_void_star &output_items);
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_FRAME_SYNC_IMPL_H */
