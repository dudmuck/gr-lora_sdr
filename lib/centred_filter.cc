#include "centred_filter.h"

#include <cmath>
#include <complex>
#include <numeric>
#include <volk/volk.h>

namespace gr {
    namespace lora_sdr {

        void centred_filter::configure(int os_factor) {
            m_os_factor = os_factor;
            const double cutoff = CUTOFF / os_factor;
            const double half_window = 53 / 22.0 * os_factor / TRANSITION / 2; // Hamming window, as in firdes
            m_half_length = std::ceil(half_window);
            m_n_taps = 2 * m_half_length + 1;
            m_moved_taps.resize(m_n_taps);
            m_taps.assign(STEPS, std::vector<float>(m_n_taps));
            for (int step = 0; step < STEPS; step++) {
                std::vector<float> &taps = m_taps[step];
                for (int i = 0; i < m_n_taps; i++) {
                    const double t = (double)step / STEPS + m_half_length - i; // from the input sample to the output sample
                    if (std::abs(t) >= half_window)
                        continue;
                    const double window = 0.54 + 0.46 * std::cos(M_PI * t / half_window);
                    taps[i] = window * (t == 0 ? 2 * cutoff : std::sin(2 * M_PI * cutoff * t) / (M_PI * t));
                }
                const float sum = std::accumulate(taps.begin(), taps.end(), 0.0f);
                for (float &tap : taps)
                    tap /= sum; // gain 1 at the carrier
            }
        }

        void centred_filter::filter(gr_complex *symbol, int n_chips, const gr_complex *samples, int first, int end, double position, double carrier) {
            const long steps = std::lround(position * STEPS);
            const int whole = std::floor((double)steps / STEPS);
            const int step = steps - (long)whole * STEPS;

            const double frequency = 2 * M_PI * carrier / m_os_factor;
            const std::complex<double> rotation = std::polar(1.0, -frequency);
            std::complex<double> phase = std::polar(1.0, frequency * ((double)step / STEPS + m_half_length));
            for (int i = 0; i < m_n_taps; i++) {
                m_moved_taps[i] = gr_complex(phase) * m_taps[step][i];
                phase *= rotation;
            }

            for (int i = 0; i < n_chips; i++) {
                const int start = whole - m_half_length + m_os_factor * i;
                symbol[i] = 0;
                if (start >= first && start + m_n_taps <= end)
                    volk_32fc_x2_dot_prod_32fc(&symbol[i], &samples[start], m_moved_taps.data(), m_n_taps);
            }
        }

    } // namespace lora_sdr
} // namespace gr
