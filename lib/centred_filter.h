#ifndef INCLUDED_LORA_SDR_CENTRED_FILTER_H
#define INCLUDED_LORA_SDR_CENTRED_FILTER_H

#include <volk/volk_alloc.hh>
#include <gnuradio/gr_complex.h>
#include <vector>

namespace gr {
  namespace lora_sdr {

    /**
     *  \brief  Channel filter around the carrier of a frame, which takes one sample per chip.
     *
     *  The crystals of transmitter and receiver put the carrier a bit beside the channel. A filter around the channel then
     *  cuts off one side of the signal, and lets noise in on the other one. This low-pass filter is moved to the carrier, so
     *  it can be as narrow as the signal. It calculates only the samples that are needed, at any time between two samples of
     *  the input.
     */
    class centred_filter
    {
    public:
      /// Calculate the filter for a number of samples per chip
      void configure(int os_factor);

      /// Samples needed before and after the time of an output sample, rounded down
      int length() const { return m_half_length + 1; }

      /**
       *  \brief  Filter a symbol
       *
       *  \param  symbol
       *          The output, one sample per chip. Those too close to an end of the input are 0.
       *  \param  n_chips
       *          The number of chips
       *  \param  samples
       *          The input
       *  \param  first
       *          Index of the first sample that can be read, which can be negative
       *  \param  end
       *          Index after the last sample
       *  \param  position
       *          Time of the first chip in the input, in samples
       *  \param  carrier
       *          Frequency of the carrier, relative to the bandwidth
       */
      void filter(gr_complex *symbol, int n_chips, const gr_complex *samples, int first, int end, double position, double carrier);

    private:
      static constexpr double CUTOFF = 0.5;     ///< where half of the amplitude is left, relative to the bandwidth
      static constexpr double TRANSITION = 0.1; ///< width of the transition, relative to the bandwidth
      static constexpr int STEPS = 32;          ///< times between two samples of the input

      int m_os_factor = 1;
      int m_half_length = 0;
      int m_n_taps = 0;
      std::vector<std::vector<float>> m_taps; ///< low-pass filter for each of the STEPS times
      volk::vector<gr_complex> m_moved_taps;  ///< one of them, moved to the carrier
    };

  } // namespace lora_sdr
} // namespace gr

#endif /* INCLUDED_LORA_SDR_CENTRED_FILTER_H */
