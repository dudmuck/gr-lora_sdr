#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include <algorithm>
#include <array>
#include <cmath>
#include <functional>
#include <limits>
#include <numeric>
#include <vector>
#include <gnuradio/io_signature.h>
#include <volk/volk_alloc.hh>
#include "frame_sync_impl.h"

namespace gr
{
    namespace lora_sdr
    {

        frame_sync::sptr
        frame_sync::make(uint32_t center_freq, uint32_t bandwidth, uint8_t sf, bool impl_head, std::vector<uint16_t> sync_word, uint8_t os_factor, uint16_t preamble_len, bool legacy_sf56, bool invert_iq, bool carrier_search, double input_delay)
        {
            return gnuradio::get_initial_sptr(new frame_sync_impl(center_freq, bandwidth, sf, impl_head, sync_word, os_factor, preamble_len, legacy_sf56, invert_iq, carrier_search, input_delay));
        }

        /*
         * The private constructor
         */
        frame_sync_impl::frame_sync_impl(uint32_t center_freq, uint32_t bandwidth, uint8_t sf, bool impl_head, std::vector<uint16_t> sync_word, uint8_t os_factor, uint16_t preamble_len, bool legacy_sf56, bool invert_iq, bool carrier_search, double input_delay)
            : gr::block("frame_sync",
                        gr::io_signature::make(1, 2, sizeof(gr_complex)),
                        gr::io_signature::make2(1, 2, sizeof(gr_complex), sizeof(float)))
        {
            m_state = DETECT;
            m_legacy_sf56 = legacy_sf56;
            m_invert_iq = invert_iq;
            m_carrier_search = carrier_search;
            m_center_freq = center_freq;
            m_bw = bandwidth;
            m_input_delay = input_delay;
            m_sf = sf;

            m_sync_word_param = sync_word;
            set_sync_words();
            m_os_factor = os_factor;
            if (preamble_len < 5)
            {
                std::cerr << RED << " Preamble length should be greater than 5!" << RESET << std::endl;
            }

            m_preamb_len = preamble_len;
            net_ids.resize(2, 0);

            m_n_up_req = preamble_len - 3;
            up_symb_to_use = m_n_up_req - 1;

            m_sto_frac = 0.0;

            m_impl_head = impl_head;

            m_number_of_bins = (uint32_t)(1u << m_sf);
            m_samples_per_symbol = m_number_of_bins * m_os_factor;
            additional_symbol_samp.resize(2 * m_samples_per_symbol);
            m_upchirp.resize(m_number_of_bins);
            m_downchirp.resize(m_number_of_bins);
            preamble_upchirps.resize(m_preamb_len * m_number_of_bins);
            preamble_raw_up.resize((m_preamb_len + 3) * m_samples_per_symbol);
            CFO_frac_correc.resize(m_number_of_bins);
            CFO_SFO_frac_correc.resize(m_number_of_bins);
            symb_corr.resize(m_number_of_bins);
            in_down.resize(m_number_of_bins);
            preamble_raw.resize(m_preamb_len * m_number_of_bins);
            net_id_samp.resize(m_samples_per_symbol * 2.5); // we should be able to move up to one quarter of symbol in each direction

            build_ref_chirps(&m_upchirp[0], &m_downchirp[0], m_sf);
            init_window_powers();
            configure_patterns();
            m_filter.configure(m_os_factor);

            bin_idx = 0;
            symbol_cnt = 0;
            k_hat = 0;
            preamb_up_vals.resize(m_n_up_req, 0);
            frame_cnt = 0;
            m_symb_numb = 0;

            init_fft();
            // register message ports
            message_port_register_in(pmt::mp("frame_info"));
            set_msg_handler(pmt::mp("frame_info"), [this](pmt::pmt_t msg)
                            { this->frame_info_handler(msg); });

            message_port_register_in(pmt::mp("noise_est"));
            set_msg_handler(pmt::mp("noise_est"), [this](pmt::pmt_t msg)
                            { this->noise_est_handler(msg); });

#ifdef GRLORA_DEBUG
            preamb_file.open("../../matlab/SFO/preamb.txt", std::ios::out | std::ios::trunc);
#endif
            // start_off_file.open("../../matlab/Raspi_HAT/start_off_file.txt", std::ios::out | std::ios::trunc);
            // detect_file.open("../../matlab/SFO/detect.txt", std::ios::out | std::ios::trunc);
            // netid_file.open("../../matlab/SFO/net_id.txt", std::ios::out | std::ios::trunc);
            // netid_corr_file.open("../../matlab/SFO/net_id_corr.txt", std::ios::out | std::ios::trunc);
        }

        /*
         * Our virtual destructor.
         */
        frame_sync_impl::~frame_sync_impl()
        {
        }
        int frame_sync_impl::my_roundf(float number) const
        {
            int ret_val = (int)(number > 0 ? int(number + 0.5) : std::ceil(number - 0.5));
            return ret_val;
        }
        void frame_sync_impl::forecast(int noutput_items, gr_vector_int &ninput_items_required)
        {
            ninput_items_required[0] = m_os_factor * (m_number_of_bins + 2) + history() - 1;
            if (ninput_items_required.size() > 1)
                ninput_items_required[1] = ninput_items_required[0] + m_filter.length();
        }

        bool frame_sync_impl::check_topology(int ninputs, int noutputs)
        {
            // The filter also needs samples before a symbol, which can begin up to one sample early. GNU Radio has the same
            // history for both inputs.
            set_history(ninputs > 1 ? m_filter.length() + 2 : 1);
            m_use_carriers = m_carrier_search && ninputs > 1;
            return true;
        }

        float frame_sync_impl::estimate_CFO_frac(gr_complex *samples)
        {
            int k0;
            float cfo_frac;
            double Y_1, Y0, Y1, u, v, ka, wa, k_residual;
            std::vector<gr_complex> CFO_frac_correc_aug(up_symb_to_use * m_number_of_bins); ///< CFO frac correction vector
            std::vector<gr_complex> dechirped(up_symb_to_use * m_number_of_bins);
            kiss_fft_cpx *cx_in_cfo = new kiss_fft_cpx[2 * up_symb_to_use * m_number_of_bins];
            kiss_fft_cpx *cx_out_cfo = new kiss_fft_cpx[2 * up_symb_to_use * m_number_of_bins];

            std::vector<float> fft_mag_sq(2 * up_symb_to_use * m_number_of_bins);
            kiss_fft_cfg cfg_cfo = kiss_fft_alloc(2 * up_symb_to_use * m_number_of_bins, 0, 0, 0);
            // create longer downchirp
            std::vector<gr_complex> downchirp_aug(up_symb_to_use * m_number_of_bins);
            for (int i = 0; i < up_symb_to_use; i++)
            {
                memcpy(&downchirp_aug[i * m_number_of_bins], &m_downchirp[0], m_number_of_bins * sizeof(gr_complex));
            }

            // Dechirping
            volk_32fc_x2_multiply_32fc(&dechirped[0], samples, &downchirp_aug[0], up_symb_to_use * m_number_of_bins);
            // prepare FFT
            for (uint32_t i = 0; i < 2 * up_symb_to_use * m_number_of_bins; i++)
            {
                if (i < up_symb_to_use * m_number_of_bins)
                {
                    cx_in_cfo[i].r = dechirped[i].real();
                    cx_in_cfo[i].i = dechirped[i].imag();
                }
                else
                { // add padding
                    cx_in_cfo[i].r = 0;
                    cx_in_cfo[i].i = 0;
                }
            }
            // do the FFT
            kiss_fft(cfg_cfo, cx_in_cfo, cx_out_cfo);
            // Get magnitude
            for (uint32_t i = 0u; i < 2 * up_symb_to_use * m_number_of_bins; i++)
            {
                fft_mag_sq[i] = cx_out_cfo[i].r * cx_out_cfo[i].r + cx_out_cfo[i].i * cx_out_cfo[i].i;
            }
            free(cfg_cfo);
            delete[] cx_in_cfo;
            delete[] cx_out_cfo;
            // get argmax here
            k0 = std::distance(std::begin(fft_mag_sq), std::max_element(std::begin(fft_mag_sq), std::end(fft_mag_sq)));

            // get three spectral lines
            Y_1 = fft_mag_sq[mod(k0 - 1, 2 * up_symb_to_use * m_number_of_bins)];
            Y0 = fft_mag_sq[k0];
            Y1 = fft_mag_sq[mod(k0 + 1, 2 * up_symb_to_use * m_number_of_bins)];
            // set constant coeff
            u = 64 * m_number_of_bins / 406.5506497; // from Cui yang (15)
            v = u * 2.4674;
            // RCTSL
            wa = (Y1 - Y_1) / (u * (Y1 + Y_1) + v * Y0);
            ka = wa * m_number_of_bins / M_PI;
            k_residual = fmod((k0 + ka) / 2 / up_symb_to_use, 1);
            cfo_frac = k_residual - (k_residual > 0.5 ? 1 : 0);
            // Correct CFO frac in preamble
            for (uint32_t n = 0; n < up_symb_to_use * m_number_of_bins; n++)
            {
                CFO_frac_correc_aug[n] = gr_expj(-2 * M_PI * (cfo_frac) / m_number_of_bins * n);
            }

            volk_32fc_x2_multiply_32fc(&preamble_upchirps[0], samples, &CFO_frac_correc_aug[0], up_symb_to_use * m_number_of_bins);

            return cfo_frac;
        }
        float frame_sync_impl::estimate_CFO_frac_Bernier(gr_complex *samples)
        {
            std::vector<int> k0(up_symb_to_use);
            float cfo_frac;
            std::vector<gr_complex> CFO_frac_correc_aug(up_symb_to_use * m_number_of_bins); ///< CFO frac correction vector
            std::vector<double> k0_mag(up_symb_to_use);
            std::vector<gr_complex> fft_val(up_symb_to_use * m_number_of_bins);

            std::vector<gr_complex> dechirped(m_number_of_bins);
            kiss_fft_cpx *cx_in_cfo = new kiss_fft_cpx[m_number_of_bins];
            kiss_fft_cpx *cx_out_cfo = new kiss_fft_cpx[m_number_of_bins];
            std::vector<float> fft_mag_sq(m_number_of_bins);
            for (size_t i = 0; i < m_number_of_bins; i++)
            {
                fft_mag_sq[i] = 0;
            }
            kiss_fft_cfg cfg_cfo = kiss_fft_alloc(m_number_of_bins, 0, 0, 0);
            for (int i = 0; i < up_symb_to_use; i++)
            {
                // Dechirping
                volk_32fc_x2_multiply_32fc(&dechirped[0], &samples[m_number_of_bins * i], &m_downchirp[0], m_number_of_bins);
                // prepare FFT
                for (uint32_t j = 0; j < m_number_of_bins; j++)
                {
                    cx_in_cfo[j].r = dechirped[j].real();
                    cx_in_cfo[j].i = dechirped[j].imag();
                }
                // do the FFT
                kiss_fft(cfg_cfo, cx_in_cfo, cx_out_cfo);
                // Get magnitude

                for (uint32_t j = 0u; j < m_number_of_bins; j++)
                {
                    fft_mag_sq[j] = cx_out_cfo[j].r * cx_out_cfo[j].r + cx_out_cfo[j].i * cx_out_cfo[j].i;
                    fft_val[j + i * m_number_of_bins] = gr_complex(cx_out_cfo[j].r, cx_out_cfo[j].i);
                }
                k0[i] = std::distance(std::begin(fft_mag_sq), std::max_element(std::begin(fft_mag_sq), std::end(fft_mag_sq)));

                k0_mag[i] = fft_mag_sq[k0[i]];
            }
            free(cfg_cfo);
            delete[] cx_in_cfo;
            delete[] cx_out_cfo;
            // get argmax
            int idx_max = k0[std::distance(std::begin(k0_mag), std::max_element(std::begin(k0_mag), std::end(k0_mag)))];
            gr_complex four_cum(0.0f, 0.0f);
            for (int i = 0; i < up_symb_to_use - 1; i++)
            {
                four_cum += fft_val[idx_max + m_number_of_bins * i] * std::conj(fft_val[idx_max + m_number_of_bins * (i + 1)]);
            }
            cfo_frac = -std::arg(four_cum) / 2 / M_PI;
            // Correct CFO in preamble
            for (uint32_t n = 0; n < up_symb_to_use * m_number_of_bins; n++)
            {
                CFO_frac_correc_aug[n] = gr_expj(-2 * M_PI * cfo_frac / m_number_of_bins * n);
            }
            volk_32fc_x2_multiply_32fc(&preamble_upchirps[0], samples, &CFO_frac_correc_aug[0], up_symb_to_use * m_number_of_bins);
            return cfo_frac;
        }

        float frame_sync_impl::estimate_STO_frac()
        {
            int k0;
            double Y_1, Y0, Y1, u, v, ka, wa, k_residual;
            float sto_frac = 0;

            std::vector<gr_complex> dechirped(m_number_of_bins);
            kiss_fft_cpx *cx_in_sto = new kiss_fft_cpx[2 * m_number_of_bins];
            kiss_fft_cpx *cx_out_sto = new kiss_fft_cpx[2 * m_number_of_bins];

            std::vector<float> fft_mag_sq(2 * m_number_of_bins);
            for (size_t i = 0; i < 2 * m_number_of_bins; i++)
            {
                fft_mag_sq[i] = 0;
            }
            kiss_fft_cfg cfg_sto = kiss_fft_alloc(2 * m_number_of_bins, 0, 0, 0);

            for (int i = 0; i < up_symb_to_use; i++)
            {
                // Dechirping
                volk_32fc_x2_multiply_32fc(&dechirped[0], &preamble_upchirps[m_number_of_bins * i], &m_downchirp[0], m_number_of_bins);

                // prepare FFT
                for (uint32_t j = 0; j < 2 * m_number_of_bins; j++)
                {
                    if (j < m_number_of_bins)
                    {
                        cx_in_sto[j].r = dechirped[j].real();
                        cx_in_sto[j].i = dechirped[j].imag();
                    }
                    else
                    { // add padding
                        cx_in_sto[j].r = 0;
                        cx_in_sto[j].i = 0;
                    }
                }
                // do the FFT
                kiss_fft(cfg_sto, cx_in_sto, cx_out_sto);
                // Get magnitude
                for (uint32_t j = 0u; j < 2 * m_number_of_bins; j++)
                {
                    fft_mag_sq[j] += cx_out_sto[j].r * cx_out_sto[j].r + cx_out_sto[j].i * cx_out_sto[j].i;
                }
            }
            free(cfg_sto);
            delete[] cx_in_sto;
            delete[] cx_out_sto;

            // get argmax here
            k0 = std::distance(std::begin(fft_mag_sq), std::max_element(std::begin(fft_mag_sq), std::end(fft_mag_sq)));

            // get three spectral lines
            Y_1 = fft_mag_sq[mod(k0 - 1, 2 * m_number_of_bins)];
            Y0 = fft_mag_sq[k0];
            Y1 = fft_mag_sq[mod(k0 + 1, 2 * m_number_of_bins)];

            // set constant coeff
            u = 64 * m_number_of_bins / 406.5506497; // from Cui yang (eq.15)
            v = u * 2.4674;
            // RCTSL
            wa = (Y1 - Y_1) / (u * (Y1 + Y_1) + v * Y0);
            ka = wa * m_number_of_bins / M_PI;
            k_residual = fmod((k0 + ka) / 2, 1);
            sto_frac = k_residual - (k_residual > 0.5 ? 1 : 0);

            return sto_frac;
        }

        void frame_sync_impl::refine_frac_offsets(const gr_complex *upchirps, int n_upchirps)
        {
            const int fft_size = 2 * m_number_of_bins; // with padding
            std::vector<gr_complex> dechirped(fft_size, 0);
            std::vector<gr_complex> ffts(n_upchirps * fft_size);
            std::vector<float> power(fft_size, 0);
            kiss_fft_cfg cfg = kiss_fft_alloc(fft_size, 0, 0, 0);
            for (int i = 0; i < n_upchirps; i++)
            {
                volk_32fc_x2_multiply_32fc(&dechirped[0], &upchirps[i * m_number_of_bins], &m_downchirp[0], m_number_of_bins);
                gr_complex *fft = &ffts[i * fft_size];
                kiss_fft(cfg, reinterpret_cast<const kiss_fft_cpx *>(&dechirped[0]), reinterpret_cast<kiss_fft_cpx *>(fft));
                for (int j = 0; j < fft_size; j++)
                    power[j] += std::norm(fft[j]);
            }
            free(cfg);

            int k0 = 0; // the integer offsets are corrected, so the peak is close to zero
            for (int k = -3; k <= 3; k++)
                if (power[mod(k, fft_size)] > power[mod(k0, fft_size)])
                    k0 = k;
            const int peak = mod(k0, fft_size);
            // position of the peak: what is left of the CFO and the STO together, see estimate_STO_frac()
            const double Y_1 = power[mod(peak - 1, fft_size)], Y0 = power[peak], Y1 = power[mod(peak + 1, fft_size)];
            const double u = 64 * m_number_of_bins / 406.5506497, v = u * 2.4674;
            const double ka = (Y1 - Y_1) / (u * (Y1 + Y_1) + v * Y0) * m_number_of_bins / M_PI;
            m_upchirp_offset = (k0 + ka) / 2;

            // The carrier turns the phase from one symbol to the next, and faster and faster when it drifts (in bins per
            // symbol). Returns how well the phases fit to a drift, 1 for the same phase and amplitude in all upchirps, and the
            // turn in the middle of them.
            const double middle = (n_upchirps - 1) / 2.0;
            const auto coherence = [&](double drift, double &turn) {
                std::vector<gr_complex> symbols(n_upchirps);
                gr_complex turns(0, 0), sum(0, 0);
                float energy = 0;
                for (int i = 0; i < n_upchirps; i++)
                {
                    symbols[i] = ffts[i * fft_size + peak] * gr_expj(-M_PI * drift * (i - middle) * (i - middle));
                    energy += std::norm(symbols[i]);
                    if (i > 0)
                        turns += symbols[i] * std::conj(symbols[i - 1]);
                }
                turn = std::arg(turns) / (2 * M_PI);
                for (int i = 0; i < n_upchirps; i++)
                    sum += symbols[i] * gr_expj(-2 * M_PI * turn * i);
                return energy > 0 ? std::abs(sum) / std::sqrt(n_upchirps * energy) : 0;
            };
            double drift = 0, turn;
            float best = coherence(0, turn);
            if (best < MIN_COHERENCE)
            {
                for (int i = -MAX_DRIFT; i <= MAX_DRIFT; i++)
                {
                    double new_turn;
                    const float value = coherence(i / 100.0, new_turn);
                    if (value > best)
                    {
                        best = value;
                        drift = i / 100.0;
                        turn = new_turn;
                    }
                }
                if (best < MIN_COHERENCE)
                    return;
            }

            double cfo_diff = turn - m_cfo_frac; // the correction of upchirps begins again in each symbol, so it doesn't change the turn
            cfo_diff -= std::round(cfo_diff);

            const float used_sto_frac = (float)my_roundf(m_sto_frac * m_os_factor) / m_os_factor; // upchirps are aligned to a sample

            m_sto_frac = used_sto_frac + m_upchirp_offset - cfo_diff;
            m_cfo_frac += cfo_diff + drift * (n_upchirps / 2.0 + 2); // at the end of the network identifiers
            for (uint32_t n = 0; n < m_number_of_bins; n++)
                CFO_frac_correc[n] = gr_expj(-2 * M_PI * m_cfo_frac / m_number_of_bins * n);
        }

        void frame_sync_impl::init_fft()
        {
            std::unique_ptr<gr::fft::fft_complex_fwd> &fft = m_ffts[m_sf];
            if (!fft)
                fft = std::make_unique<gr::fft::fft_complex_fwd>(m_number_of_bins);
            m_fft = fft.get();
            m_power.assign(m_number_of_bins, 0);
        }

        uint32_t frame_sync_impl::get_symbol_val(const gr_complex *samples, const gr_complex *ref_chirp)
        {
            // Multiply with ideal downchirp
            volk_32fc_x2_multiply_32fc(m_fft->get_inbuf(), samples, ref_chirp, m_number_of_bins);
            // do the FFT
            m_fft->execute();
            // Get magnitude
            volk_32fc_magnitude_squared_32f(&m_power[0], m_fft->get_outbuf(), m_number_of_bins);
            // Return argmax here
            const auto peak = std::max_element(m_power.begin(), m_power.end());
            return *peak > 0 ? std::distance(m_power.begin(), peak) : -1;
        }

        int frame_sync_impl::merge_split_peak(int peak, const float *power) const
        {
            if (peak < 0)
                return peak;

            for (int step : {-1, 1})
                if (power[2 * mod(peak + 2 * step, m_number_of_bins)] > power[2 * peak] / 2)
                    return mod(peak + step, m_number_of_bins);
            return peak;
        }

        float frame_sync_impl::normalized_powers(float *power) const
        {
            float total = 0;
            volk_32f_accumulator_s32f(&total, &m_power[0], m_number_of_bins);
            volk_32f_s32f_multiply_32f(power, &m_power[0], total > 0 ? m_number_of_bins / total : 0, m_number_of_bins);
            return total / m_number_of_bins;
        }

        std::vector<float> frame_sync_impl::symbol_powers(const gr_complex *samples, const gr_complex *ref_chirp)
        {
            get_symbol_val(samples, ref_chirp);
            return m_power;
        }

        void frame_sync_impl::init_window_powers()
        {
            m_n_windows = 0;
            m_oldest_window = 0;
            m_window_powers.assign(m_n_up_req * 2 * m_number_of_bins, 0);
            m_downchirp_half.resize(m_number_of_bins);
            for (uint32_t n = 0; n < m_number_of_bins; n++)
                m_downchirp_half[n] = m_downchirp[n] * gr_expj(-M_PI * n / m_number_of_bins);
            m_down_powers.assign(m_number_of_bins, 0);

            // The power of noise in a bin is exponentially distributed, so the sum of n windows with a mean power of 1
            // exceeds x with the probability exp(-x) * (1 + x + ... + x^(n-1) / (n-1)!). The sums between the bins are not
            // independent from their neighbours, together they are like 1.5 times as many.
            double low = m_n_up_req, high = 20 * m_n_up_req + 50;
            for (int i = 0; i < 40; i++)
            {
                const double x = (low + high) / 2;
                double term = 1, sum = 1;
                for (int k = 1; k < m_n_up_req; k++)
                {
                    term *= x / k;
                    sum += term;
                }
                (1.5 * m_number_of_bins * std::exp(-x) * sum > FALSE_SUM_RATE ? low : high) = x;
            }
            m_min_power_sum = high;
        }

        const float *frame_sync_impl::store_window(const gr_complex *samples)
        {
            const int n_bins = m_number_of_bins;
            if (m_n_windows == m_n_up_req)
            { // replace the oldest one
                m_oldest_window = (m_oldest_window + 1) % m_n_up_req;
                m_n_windows--;
            }
            const int place = (m_oldest_window + m_n_windows) % m_n_up_req;
            memcpy(&preamble_raw[place * n_bins], &in_down[0], n_bins * sizeof(gr_complex));
            copy_input(&preamble_raw_up[place * m_samples_per_symbol], samples, m_samples_per_symbol);

            float *power = &m_window_powers[place * 2 * n_bins];
            std::vector<float> bins(n_bins);
            for (int half : {0, 1})
            {
                if (half)
                    get_symbol_val(&in_down[0], &m_downchirp_half[0]);
                normalized_powers(&bins[0]);
                for (int bin = 0; bin < n_bins; bin++)
                    power[2 * bin + half] = bins[bin];
            }
            m_n_windows++;
            return power;
        }

        void frame_sync_impl::take_windows()
        {
            const auto sort = [this](std::vector<gr_complex> &samples, int window_size) {
                std::rotate(samples.begin(), samples.begin() + m_oldest_window * window_size, samples.begin() + m_n_up_req * window_size);
            };
            sort(preamble_raw, m_number_of_bins);
            sort(preamble_raw_up, m_samples_per_symbol);
            m_oldest_window = 0;
            m_n_windows = 0;
        }

        int frame_sync_impl::common_peak() const
        {
            const int n = m_n_up_req, n_bins = m_number_of_bins, n_steps = 2 * n_bins; // of half a bin
            if (m_n_windows < n)
                return -1;

            // One window with a high peak must not be enough. This is 1.5 times the share of a window at the minimum.
            const float limit = 1.5f * m_min_power_sum / n;
            const auto window = [&](int i) { return &m_window_powers[(m_oldest_window + i) % n * n_steps]; };
            std::vector<float> limited_sum(n_steps, 0);
            for (int i = 0; i < n; i++)
            {
                const float *power = window(i);
                for (int k = 0; k < n_steps; k++)
                    limited_sum[k] += std::min(power[k], limit);
            }
            int peak = std::max_element(limited_sum.begin(), limited_sum.end()) - limited_sum.begin();
            if (limited_sum[peak] < m_min_power_sum)
                return -1;

            const auto powers_close_to = [&](int k) { // in each window
                std::vector<float> powers(n, 0);
                for (int i = 0; i < n; i++)
                    for (int step = -2; step <= 2; step++)
                        powers[i] = std::max(powers[i], window(i)[mod(k + step, n_steps)]);
                return powers;
            };
            // The limit makes the bins next to a strong peak as high as the peak, so look for one that is in two windows.
            std::vector<float> sum(n_steps, 0);
            for (int i = 0; i < n; i++)
                volk_32f_x2_add_32f(&sum[0], &sum[0], window(i), n_steps);
            const int highest = std::max_element(sum.begin(), sum.end()) - sum.begin();
            std::vector<float> powers = powers_close_to(highest);
            std::nth_element(powers.begin(), powers.begin() + 1, powers.end(), std::greater<float>());
            if (powers[1] > 2 * limit)
                peak = highest;
            if (limited_sum[peak] < m_min_power_sum)
                return -1;

            // When the oldest window doesn't have the peak, the preamble began after it: wait for the next window
            powers = powers_close_to(peak);
            const float oldest = powers[0];
            std::sort(powers.begin() + 1, powers.end());
            const float median = (powers[n / 2] + powers[(n + 1) / 2]) / 2; // of the others
            if (oldest < median / 4)
                return -1;

            for (float &power : limited_sum)
                power -= n; // the noise
            // the higher one of the two bins next to a peak in the middle
            int bin = peak / 2;
            if (peak % 2 && limited_sum[mod(peak + 1, n_steps)] > limited_sum[peak - 1])
                bin = mod(bin + 1, n_bins);
            return merge_split_peak(bin, &limited_sum[0]);
        }

        bool frame_sync_impl::is_wide_peak(int bin) const
        {
            const int n_steps = 2 * m_number_of_bins; // of half a bin
            const auto sum = [&](int step) { // of all windows, without the noise
                float power = -m_n_windows;
                for (int i = 0; i < m_n_windows; i++)
                    power += m_window_powers[(m_oldest_window + i) % m_n_up_req * n_steps + mod(2 * bin + step, n_steps)];
                return power;
            };
            float peak = 0, beside = 0;
            for (int step = -2; step <= 2; step++)
                peak = std::max(peak, sum(step));
            for (int step = 5; step <= 8; step++) // a chirp between two bins has little power there
                beside += (sum(-step) + sum(step)) / 8;
            return beside > MAX_POWER_BESIDE_PEAK * peak;
        }

        void frame_sync_impl::downsample(const gr_complex *samples)
        {
            for (uint32_t ii = 0; ii < m_number_of_bins; ii++)
                in_down[ii] = samples[(int)(m_os_factor / 2 + m_os_factor * ii - my_roundf(m_sto_frac * m_os_factor))];
            if (m_invert_iq)
                volk_32fc_conjugate_32fc(&in_down[0], &in_down[0], m_number_of_bins);
        }

        int frame_sync_impl::detect_preamble(const gr_complex *samples)
        {
            const int highest_bin = get_symbol_val(&in_down[0], &m_downchirp[0]);
            bin_idx_new = merge_split_peak(highest_bin, store_window(&samples[(int)(m_os_factor / 2)]));

            // look for consecutive reference upchirps, and only keep the previous values that match the new one
            const int matching = matching_windows(bin_idx_new);
            std::copy_n(preamb_up_vals.begin() + symbol_cnt - matching, matching, preamb_up_vals.begin());
            symbol_cnt = matching;
            preamb_up_vals[symbol_cnt] = bin_idx_new;
            symbol_cnt++;

            // noise or another signal can have the highest bin in some of the windows
            const bool all_match = symbol_cnt == (int)(m_n_up_req);
            const int peak = all_match ? most_frequent(&preamb_up_vals[0], preamb_up_vals.size()) : common_peak();
            if (peak == -1 || !is_wide_peak(peak))
                return peak;
            if (all_match)
            { // go on without the oldest value
                std::copy(preamb_up_vals.begin() + 1, preamb_up_vals.end(), preamb_up_vals.begin());
                symbol_cnt--;
            }
            return -1;
        }

        int frame_sync_impl::matching_windows(int bin) const
        {
            if (bin == -1 || symbol_cnt == 0 || preamb_up_vals[symbol_cnt - 1] == -1)
                return 0;
            if (abs(symbol_distance(bin, preamb_up_vals[symbol_cnt - 1])) <= 1)
                return symbol_cnt;

            int lowest = 0, highest = 0, n = 0;
            for (; n < symbol_cnt; n++)
            {
                const int distance = symbol_distance(bin, preamb_up_vals[symbol_cnt - 1 - n]);
                lowest = std::min(lowest, distance);
                highest = std::max(highest, distance);
                if (highest - lowest > 2)
                    break;
            }
            return n;
        }

        bool frame_sync_impl::is_upchirp(int bin) const
        {
            if (bin == -1 || abs(symbol_distance(0, bin)) > 2)
                return false;
            return !m_check_sync_words[0] || abs(symbol_distance(up_val, bin)) <= abs(symbol_distance(m_sync_words[0] + up_val, bin));
        }

        bool frame_sync_impl::is_preamble_continued() const
        {
            if (!m_check_sync_words[0] || bin_idx == -1 || abs(symbol_distance(m_sync_words[0], net_ids[0])) <= 2)
                return false;
            const int distance = std::min(abs(symbol_distance(0, bin_idx)), abs(symbol_distance(m_sync_words[0], bin_idx)));
            return distance <= 2 && distance <= abs(symbol_distance(m_sync_words[1], bin_idx));
        }

        bool frame_sync_impl::is_downchirp(float max_upchirp_power)
        {
            const auto highest_power = [this](gr_complex *ref_chirp) {
                const int bin = get_symbol_val(&symb_corr[0], ref_chirp);
                return bin == -1 ? 0 : bin_power(bin);
            };
            return max_upchirp_power * highest_power(&m_upchirp[0]) > highest_power(&m_downchirp[0]);
        }

        float frame_sync_impl::bin_power(int bin) const
        {
            return m_power[mod(bin, m_number_of_bins)];
        }

        std::vector<float> frame_sync_impl::upchirp_powers(const gr_complex *upchirps, int n, float &highest_peak)
        {
            std::vector<float> powers(n), power(m_number_of_bins);
            highest_peak = 0;
            for (int i = 0; i < n; i++)
            {
                get_symbol_val(&upchirps[i * m_number_of_bins], &m_downchirp[0]);
                const float mean = normalized_powers(&power[0]);
                float peak = 0;
                for (int bin = -2; bin <= 2; bin++) // as in is_upchirp()
                    peak = std::max(peak, power[mod(bin, m_number_of_bins)]);
                powers[i] = mean * peak;
                highest_peak = std::max(highest_peak, peak);
            }
            std::sort(powers.begin(), powers.end());
            return powers;
        }

        bool frame_sync_impl::is_other_preamble() const
        {
            if (symbol_cnt != NET_ID2 || !m_check_sync_words[0] || !m_check_sync_words[1] || bin_idx == -1 || net_ids[0] == -1)
                return false;
            return abs(symbol_distance(net_ids[0], bin_idx)) <= 1 && abs(symbol_distance(m_sync_words[0], m_sync_words[1])) > 2;
        }

        bool frame_sync_impl::find_disturbed_net_ids(const gr_complex *net_id_symbols, float min_power, float min_sum, float upchirp_power,
                                                     int &offset)
        {
            std::vector<float> power(m_number_of_bins);
            const auto power_at = [&](int bin) { return power[mod(bin, m_number_of_bins)]; };
            // both identifiers have the same offset
            float lowest[3], sum[3] = {0, 0, 0}, total[3] = {0, 0, 0};
            bool is_other[3] = {false, false, false};
            std::fill_n(lowest, 3, std::numeric_limits<float>::max());
            for (int id = 0; id < 2; id++)
            {
                get_symbol_val(&net_id_symbols[id * m_number_of_bins], &m_downchirp[0]);
                const float mean = normalized_powers(&power[0]);
                for (int i = 0; i < 3; i++)
                {
                    const float normalized = power_at(m_sync_words[id] + i - 1), absolute = mean * normalized;
                    lowest[i] = std::min(lowest[i], absolute);
                    total[i] += absolute;
                    sum[i] += normalized;
                    // Another sync word can differ in one identifier only. Then this one has a peak at another multiple of 8 with
                    // about the power of the upchirps, and the expected bin has noise or another signal.
                    for (int symbol = 0; symbol < std::min<int>(m_number_of_bins, 16 * 8); symbol += 8)
                    {
                        const int bin = symbol + i - 1;
                        const float other = power_at(bin);
                        if (abs(symbol_distance(m_sync_words[id], symbol)) > 2 && other > normalized &&
                            other >= std::max(power_at(bin - 1), power_at(bin + 1)) && mean * other <= MAX_NET_ID_POWER * upchirp_power)
                            is_other[i] = true;
                    }
                }
            }
            const int best = std::max_element(total, total + 3) - total;
            offset = best - 1;
            return lowest[best] >= min_power && sum[best] >= min_sum && !is_other[best];
        }

        bool frame_sync_impl::fits_other_sync_word(const gr_complex *net_id_symbols, int n_upchirps, int &offset)
        {
            // The upchirps again, now with the final corrections
            std::vector<gr_complex> symbol(m_number_of_bins);
            std::vector<std::array<gr_complex, 3>> upchirps; // around bin 0
            float power[3] = {0, 0, 0};
            const int start = (int)m_os_factor * ((int)m_number_of_bins - k_hat + m_cfo_int) - my_roundf(m_os_factor * m_sto_frac);
            for (int i = std::max(0, n_upchirps - MAX_FITTED_UPCHIRPS); i < n_upchirps; i++)
            {
                const int first = start + i * (int)m_samples_per_symbol;
                if (first < 0 || first + m_samples_per_symbol > preamble_raw_up.size())
                    continue;
                for (uint32_t n = 0; n < m_number_of_bins; n++)
                    symbol[n] = preamble_raw_up[first + n * m_os_factor] * CFO_frac_correc[n] *
                                gr_complex(gr_expj(-2 * M_PI * m_cfo_int / m_number_of_bins * n));
                get_symbol_val(&symbol[0], &m_downchirp[0]);
                const gr_complex *bins = m_fft->get_outbuf();
                upchirps.push_back({bins[m_number_of_bins - 1], bins[0], bins[1]});
                for (int k = 0; k < 3; k++)
                    power[k] += std::norm(upchirps.back()[k]);
            }
            offset = std::max_element(power, power + 3) - power - 1;
            const int n = upchirps.size();
            if (n < 2)
                return false;
            float upchirp_power = 0;
            for (const auto &upchirp : upchirps)
                upchirp_power = std::max(upchirp_power, std::norm(upchirp[offset + 1]));

            // Network identifiers are multiples of 8, with about the power of the upchirps. Where the expected one is much higher,
            // it is right, also when the carrier drifts so fast that its phase doesn't fit. When the time is wrong by one chip, the
            // phase of a network identifier changes with its value. When the carrier frequency is wrong by one bin, it doesn't. The
            // time moves upchirps and downchirps in opposite directions, the frequency in the same.
            const int down_offset = symbol_distance(0, down_val) - 2 * m_cfo_int;
            const int time_offset = (offset - down_offset) % 2 == 0 ? (offset - down_offset) / 2 : offset;
            std::vector<gr_complex> others[2];
            gr_complex expected[2], highest[2] = {0, 0};
            float noise = 0;
            for (int id = 0; id < 2; id++)
            {
                get_symbol_val(&net_id_symbols[id * m_number_of_bins], &m_downchirp[0]);
                const auto value = [&](int net_id) {
                    return m_fft->get_outbuf()[mod(net_id + offset, m_number_of_bins)] *
                           gr_complex(gr_expj(-2 * M_PI * net_id * time_offset / m_number_of_bins));
                };
                expected[id] = value(m_sync_words[id]);
                for (int net_id = 0; net_id < std::min<int>(m_number_of_bins, 16 * 8); net_id += 8)
                {
                    const gr_complex other = value(net_id);
                    const float ratio = std::norm(other) / std::norm(expected[id]);
                    const float max_power = ratio >= CLEAR_OTHER_POWER ? MAX_CLEAR_OTHER_POWER : MAX_NET_ID_POWER;
                    if (abs(symbol_distance(m_sync_words[id], net_id)) > 2 && ratio >= MIN_OTHER_POWER &&
                        std::norm(other) <= max_power * upchirp_power)
                    {
                        others[id].push_back(other);
                        if (std::norm(other) > std::norm(highest[id]))
                            highest[id] = other;
                    }
                }
                noise += std::accumulate(m_power.begin(), m_power.end(), 0.0f) / m_number_of_bins / 2;
            }

            // The highest energy of all symbols together, for all changes of the phase from one symbol to the next. Index
            // MAX_FITTED_UPCHIRPS is network identifier 1.
            using phases = std::array<gr_complex, MAX_FITTED_UPCHIRPS + 2>;
            static const std::vector<phases> all_phases = [] {
                constexpr int N_TURNS = 64, N_DRIFTS = 2;
                constexpr double DRIFT_STEP = 0.04; // bins per symbol
                std::vector<phases> all;
                for (int drift = -N_DRIFTS; drift <= N_DRIFTS; drift++)
                    for (int turn = 0; turn < N_TURNS; turn++)
                    {
                        all.emplace_back();
                        for (int i = 0; i < MAX_FITTED_UPCHIRPS + 2; i++)
                        {
                            const double t = i - MAX_FITTED_UPCHIRPS;
                            all.back()[i] = gr_expj(-M_PI * t * (drift * DRIFT_STEP * t + 2.0 * turn / N_TURNS));
                        }
                    }
                return all;
            }();
            float level = 0, energy = 0, other_energy = 0;
            for (const phases &phase : all_phases)
            {
                const gr_complex phase_1 = phase[MAX_FITTED_UPCHIRPS], phase_2 = phase[MAX_FITTED_UPCHIRPS + 1];
                gr_complex sum(0, 0);
                for (int i = 0; i < n; i++)
                    sum += upchirps[i][offset + 1] * phase[MAX_FITTED_UPCHIRPS - n + i];
                level = std::max(level, std::norm(sum) / (n * n));
                const gr_complex with_1 = sum + expected[0] * phase_1, with_2 = sum + expected[1] * phase_2;
                energy = std::max(energy, std::norm(with_1 + expected[1] * phase_2));
                for (const gr_complex &other : others[0])
                    other_energy = std::max(other_energy, std::norm(with_2 + other * phase_1));
                for (const gr_complex &other : others[1])
                    other_energy = std::max(other_energy, std::norm(with_1 + other * phase_2));
                if (!others[0].empty() && !others[1].empty())
                    other_energy = std::max(other_energy, std::norm(sum + highest[0] * phase_1 + highest[1] * phase_2));
            }
            const bool is_clear = m_pattern_found || level > MIN_FITTED_LEVEL * MIN_FITTED_LEVEL * noise;
            return is_clear && other_energy - energy > MIN_OTHER_ENERGY_GAIN * (n + 2) * noise;
        }

        int frame_sync_impl::net_ids_counted_as_upchirps()
        {
            if (!is_first_net_id_upchirp())
                return 0;
            const bool any_second = !m_check_sync_words[1];
            if ((any_second || is_upchirp(m_sync_words[1])) && is_downchirp())
                return 2;
            if (bin_idx == -1 || is_upchirp(bin_idx))
                return 0;
            return any_second || abs(symbol_distance(m_sync_words[1], bin_idx)) <= 2 ? 1 : 0;
        }

        void frame_sync_impl::count_additional_upchirp()
        {
            if (additional_upchirps >= 3)
                std::rotate(preamble_raw_up.begin(), preamble_raw_up.begin() + m_samples_per_symbol, preamble_raw_up.end());
            else
                additional_upchirps++;
        }

        void frame_sync_impl::configure_patterns()
        {
            m_pattern.configure(m_number_of_bins, m_sync_words);
            // Up to half the distance between two carriers, which moves the downchirps twice as much. The windows are earlier when
            // the carrier is higher, so the one after the downchirps isn't complete for all of them.
            m_carrier_pattern.configure(m_number_of_bins, m_sync_words, m_number_of_bins / 2 / (N_CARRIERS - 1) + 1, sync_pattern::LENGTH - 1);
        }

        void frame_sync_impl::start_pattern()
        {
            // Without the check of the sync word, or when an identifier looks like an upchirp, there is no pattern
            if (!m_check_sync_words[0] || !m_check_sync_words[1] ||
                abs(symbol_distance(0, m_sync_words[0])) <= 2 || abs(symbol_distance(0, m_sync_words[1])) <= 2)
                return;

            std::vector<std::vector<float>> powers;
            for (int i = 0; i < up_symb_to_use; i++)
                powers.push_back(symbol_powers(&preamble_upchirps[i * m_number_of_bins], &m_downchirp[0]));
            m_pattern.start(powers);
            m_pattern_state.powers = powers;
            m_pattern_state.next_window = nitems_read(0);
            m_pattern_state.k_hat = k_hat;
            m_pattern_state.sto_frac = m_sto_frac;
            m_pattern_state.cfo_frac = m_cfo_frac;
            m_pattern_state.cfo_frac_correc = CFO_frac_correc;
            m_pattern_state.upchirps = preamble_upchirps;
            m_pattern_state.samples.assign(preamble_raw_up.begin(), preamble_raw_up.begin() + raw_up_index(0));
        }

        bool frame_sync_impl::is_pattern_end(const gr_complex *samples)
        {
            const uint64_t position = nitems_read(0);
            if (position != m_pattern_state.next_window)
            {
                if (position + m_samples_per_symbol != m_pattern_state.next_window) // not the last one again, after a rejection
                    m_pattern.stop();
                return false;
            }
            m_pattern_state.next_window += m_samples_per_symbol;

            std::vector<gr_complex> &stored = m_pattern_state.samples;
            if (m_pattern.n_windows() == sync_pattern::MAX_WINDOWS) // the oldest one is dropped
                stored.erase(stored.begin(), stored.begin() + m_samples_per_symbol);
            stored.resize(stored.size() + m_samples_per_symbol);
            copy_input(&stored[stored.size() - m_samples_per_symbol], samples, m_samples_per_symbol);

            std::vector<gr_complex> window(m_number_of_bins);
            const int start = (int)(m_os_factor / 2) - my_roundf(m_pattern_state.sto_frac * m_os_factor);
            for (uint32_t i = 0; i < m_number_of_bins; i++)
                window[i] = samples[start + (int)(m_os_factor * i)];
            if (m_invert_iq)
                volk_32fc_conjugate_32fc(&window[0], &window[0], m_number_of_bins);
            volk_32fc_x2_multiply_32fc(&window[0], &window[0], &m_pattern_state.cfo_frac_correc[0], m_number_of_bins);
            const bool found = m_pattern.add(symbol_powers(&window[0], &m_downchirp[0]), symbol_powers(&window[0], &m_upchirp[0]));
            // near the middle of the channel, the first input is as good, and one of several carriers is wrong more often
            const bool in_middle = found && std::abs(symbol_distance(0, m_pattern.down_bin())) / 2.0 < MAX_MIDDLE_CARRIER * m_number_of_bins;
            m_pattern_state.carrier_found = m_use_carriers && !in_middle && m_pattern.strength() >= MIN_CARRIER_STRENGTH && search_carriers();
            return found || m_pattern_state.carrier_found;
        }

        void frame_sync_impl::store_unfiltered(const gr_complex *samples, int window)
        {
            std::vector<gr_complex> &stored = m_pattern_state.unfiltered;
            const int n_before = history() - 1;
            const uint64_t end = nitems_read(0) + std::max(window, 0) + m_samples_per_symbol;
            if (window >= 0 || end > m_pattern_state.unfiltered_end + m_samples_per_symbol + n_before)
            { // begin again, with all samples that are there before the window
                stored.clear();
                m_pattern_state.unfiltered_end = end - m_samples_per_symbol - n_before;
            }
            if (end <= m_pattern_state.unfiltered_end) // the same window again
                return;
            const size_t needed = (sync_pattern::MAX_WINDOWS + 1) * m_samples_per_symbol + n_before;
            if (stored.size() > 2 * needed)
                stored.erase(stored.begin(), stored.end() - needed);
            const gr_complex *samples_end = samples + (end - nitems_read(0));
            stored.insert(stored.end(), samples_end - (end - m_pattern_state.unfiltered_end), samples_end);
            m_pattern_state.unfiltered_end = end;
        }

        void frame_sync_impl::filter_stored(gr_complex *out, int n, int64_t position, int step, double carrier)
        {
            const std::vector<gr_complex> &stored = m_pattern_state.unfiltered;
            const int start = position - (int64_t)(m_pattern_state.unfiltered_end - stored.size());
            // from here to there, all samples that the filter needs are stored
            const int first = std::max(0, (m_filter.length() - start + step - 1) / step);
            n = std::min(n, ((int)stored.size() - m_filter.length() - start) / step) - first;
            if (n <= 0)
                return;
            const int n_phases = m_os_factor / step; // m_filter takes one sample per chip
            std::vector<gr_complex> phase(n / n_phases + 1);
            for (int i = 0; i < n_phases; i++)
            {
                const int n_chips = (n - i + n_phases - 1) / n_phases;
                m_filter.filter(&phase[0], n_chips, &stored[0], 0, stored.size(), start + (first + i) * step, (m_invert_iq ? -carrier : carrier) / m_number_of_bins);
                if (m_invert_iq)
                    volk_32fc_conjugate_32fc(&phase[0], &phase[0], n_chips);
                for (int k = 0; k < n_chips; k++)
                    out[first + k * n_phases + i] = phase[k];
            }
        }

        bool frame_sync_impl::search_carriers()
        {
            const int n_windows = m_pattern.n_windows() - 1; // without the present one
            std::vector<gr_complex> window(m_number_of_bins);
            float highest = 0;
            for (int i = 0; i < N_CARRIERS; i++)
            {
                const int bin = (2 * i - (N_CARRIERS - 1)) * (int)m_number_of_bins / 4 / (N_CARRIERS - 1);
                const double carrier = bin + m_pattern_state.cfo_frac;
                const gr_complex step = gr_expj(-2 * M_PI * carrier / m_number_of_bins);
                bool found = false;
                m_carrier_pattern.start(m_pattern_state.powers);
                for (int k = n_windows; k > 0 && m_carrier_pattern.is_active(); k--)
                {
                    // The upchirps are in bin 0. When the carrier is a bin higher, this means that they begin a chip later.
                    const int64_t position = (int64_t)nitems_read(0) - k * (int64_t)m_samples_per_symbol + m_os_factor * bin +
                                             (int)(m_os_factor / 2) - my_roundf(m_pattern_state.sto_frac * m_os_factor);
                    std::fill(window.begin(), window.end(), 0);
                    filter_stored(&window[0], m_number_of_bins, position, m_os_factor, carrier);
                    gr_complex phase(1, 0);
                    volk_32fc_s32fc_x2_rotator2_32fc(&window[0], &window[0], &step, &phase, m_number_of_bins);
                    found = m_carrier_pattern.add(symbol_powers(&window[0], &m_downchirp[0]), symbol_powers(&window[0], &m_upchirp[0]));
                }
                if (found && m_carrier_pattern.strength() > highest)
                {
                    highest = m_carrier_pattern.strength();
                    m_pattern_state.carrier_down_val = mod(2 * bin + m_carrier_pattern.down_bin(), m_number_of_bins);
                }
            }
            return highest > 0;
        }

        void frame_sync_impl::resume_at_pattern_end()
        {
            k_hat = m_pattern_state.k_hat;
            m_sto_frac = m_pattern_state.sto_frac;
            m_cfo_frac = m_pattern_state.cfo_frac;
            CFO_frac_correc = m_pattern_state.cfo_frac_correc;
            preamble_upchirps = m_pattern_state.upchirps;
            cfo_frac_sto_frac_est = true;
            up_val = 0;
            additional_upchirps = m_pattern.first_net_id();
            down_val = m_pattern.down_bin();
            m_n_windows = 0;

            const std::vector<gr_complex> &stored = m_pattern_state.samples;
            const uint32_t net_id_start = raw_up_index(additional_upchirps) - m_samples_per_symbol / 4;
            std::copy_n(stored.begin(), std::min(stored.size(), preamble_raw_up.size()), preamble_raw_up.begin());
            std::copy_n(stored.begin() + net_id_start, net_id_samp.size(), net_id_samp.begin());
            std::copy_n(stored.end() - 2 * m_samples_per_symbol, m_samples_per_symbol, additional_symbol_samp.begin()); // the second downchirp
            if (m_pattern_state.carrier_found)
            { // the same samples again, without the loss in the filter of the first input
                down_val = m_pattern_state.carrier_down_val;
                const double carrier = symbol_distance(0, down_val) / 2.0 + m_cfo_frac;
                const int64_t start = (int64_t)(nitems_read(0) + m_samples_per_symbol) - (int64_t)stored.size();
                filter_stored(&preamble_raw_up[0], std::min(stored.size(), preamble_raw_up.size()), start, 1, carrier);
                filter_stored(&net_id_samp[0], net_id_samp.size(), start + net_id_start, 1, carrier);
            }
            m_state = SYNC;
            symbol_cnt = QUARTER_DOWN;
        }

        void frame_sync_impl::interpolate_symbol(gr_complex *symbol, const gr_complex *samples, int n_samples) const
        {
            if (m_os_factor < 2) // the signal takes the whole bandwidth, four samples aren't enough
                return;

            const float position = -sfo_cum * m_os_factor; // relative to the samples in in_down
            const int before = std::floor(position);
            const float d = position - before; // from the second one of four samples
            const float weights[4] = {-d * (d - 1) * (d - 2) / 6, (d + 1) * (d - 1) * (d - 2) / 2,
                                      -(d + 1) * d * (d - 2) / 2, (d + 1) * d * (d - 1) / 6};
            const int start = (int)(m_os_factor / 2) - my_roundf(m_sto_frac * m_os_factor) + before - 1;
            for (uint32_t i = 0; i < m_number_of_bins; i++)
            {
                const int first = start + (int)(m_os_factor * i);
                if (first < 0 || first + 4 > n_samples)
                    continue;
                gr_complex sum(0, 0);
                for (int k = 0; k < 4; k++)
                    sum += weights[k] * samples[first + k];
                symbol[i] = m_invert_iq ? std::conj(sum) : sum;
            }
        }

        void frame_sync_impl::filter_symbol(gr_complex *symbol, const gr_complex *samples, int n_samples)
        {
            const double position = (int)(m_os_factor / 2) - my_roundf(m_sto_frac * m_os_factor) - sfo_cum * m_os_factor;
            const double carrier = (double)(m_cfo_int + m_cfo_frac) / m_number_of_bins;
            m_filter.filter(symbol, m_number_of_bins, samples, 1 - (int)history(), n_samples, position, m_invert_iq ? -carrier : carrier);
            if (m_invert_iq)
                volk_32fc_conjugate_32fc(symbol, symbol, m_number_of_bins);
        }

        uint32_t frame_sync_impl::raw_up_index(int window) const
        {
            return m_samples_per_symbol * (m_n_up_req + window) - m_os_factor * k_hat - m_os_factor / 2;
        }

        float frame_sync_impl::determine_energy(const gr_complex *samples, int length = 1)
        {
            volk::vector<float> magsq_chirp(m_number_of_bins * length);
            float energy_chirp = 0;
            volk_32fc_magnitude_squared_32f(&magsq_chirp[0], samples, m_number_of_bins * length);
            volk_32f_accumulator_s32f(&energy_chirp, &magsq_chirp[0], m_number_of_bins * length);
            return energy_chirp / m_number_of_bins / length;
        }
        float frame_sync_impl::determine_snr(const gr_complex *samples)
        {
            const int max_idx = get_symbol_val(samples, &m_downchirp[0]);
            const double tot_en = std::accumulate(m_power.begin(), m_power.end(), 0.0);
            const float sig_en = bin_power(max_idx);
            return 10 * log10(sig_en / (tot_en - sig_en));
        }

        void frame_sync_impl::estimate_level(const gr_complex *upchirps, int n_upchirps, float &power, float &snr) const
        {
            // A dechirped symbol is a tone at m_upchirp_offset, so its mean without that tone is the amplitude of the signal. The
            // channel filter changes the amplitude at both ends of the chirp, so use only the middle part.
            const int first = m_number_of_bins / 8, n_used = m_number_of_bins - 2 * first;
            const double n = n_used;
            std::vector<gr_complex> reference(n_used);
            for (int i = 0; i < n_used; i++)
                reference[i] = m_downchirp[first + i] * gr_expj(-2 * M_PI * m_upchirp_offset / m_number_of_bins * i);

            double signal = 0, total = 0;
            for (int i = 0; i < n_upchirps; i++)
            {
                const gr_complex *samples = &upchirps[i * m_number_of_bins + first];
                gr_complex sum(0, 0), energy(0, 0);
                volk_32fc_x2_dot_prod_32fc(&sum, samples, &reference[0], n_used);
                volk_32fc_x2_conjugate_dot_prod_32fc(&energy, samples, samples, n_used);
                signal += std::norm(sum) / (n * n);
                total += energy.real() / n;
            }
            signal /= n_upchirps;
            total /= n_upchirps;
            // The mean also contains 1/n of the noise. The lower limits are for a signal without noise, or the other way round.
            const double noise = std::max((total - signal) * n / (n - 1), 1e-6 * total);
            signal = std::max(signal - noise / n, 1e-6 * total);
            const double tiny = std::numeric_limits<float>::min();
            power = 10 * std::log10(std::max(signal, tiny));
            snr = 10 * std::log10(std::max(signal, tiny) / std::max(noise, tiny));
        }

        int frame_sync_impl::whole_chip_error(double downchirp, double symbol_length) const
        {
            // The window below lies in the downchirps, which are 2.25 symbols long, as long as the carrier offset is in the range
            // of the synchronization.
            if (std::abs(downchirp) > m_samples_per_symbol / 4 + m_os_factor)
                return 0;

            const double n = m_number_of_bins, carrier = (m_cfo_int + m_cfo_frac) / n;
            std::vector<gr_complex> sums(3, 0);
            for (uint32_t i = 0; i < m_number_of_bins; i++)
            {
                const int sample = m_os_factor * i + m_os_factor / 2;
                const double chip = double_mod((sample - downchirp) * n / symbol_length, m_number_of_bins);
                const gr_complex dechirped = additional_symbol_samp[sample] * gr_expj(2 * M_PI * (chip * chip / (2 * n) - chip / 2 - carrier * sample / m_os_factor));
                for (int k = -1; k <= 1; k++)
                    sums[1 + k] += dechirped * gr_expj(-2 * M_PI * 2 * k / n * i);
            }
            return std::max_element(sums.begin(), sums.end(), [](gr_complex a, gr_complex b) { return std::norm(a) < std::norm(b); }) - sums.begin() - 1;
        }

        void frame_sync_impl::read_time_tags(int n_samples)
        {
            if (n_samples <= 0)
                return;
            std::vector<tag_t> tags;
            get_tags_in_window(tags, 0, 0, n_samples, pmt::string_to_symbol("rx_time"));
            for (const tag_t &tag : tags)
            {
                if (!pmt::is_tuple(tag.value) || pmt::length(tag.value) != 2)
                    continue;
                m_has_time = true;
                m_time_offset = tag.offset;
                m_time_seconds = pmt::to_uint64(pmt::tuple_ref(tag.value, 0));
                m_time_fraction = pmt::to_double(pmt::tuple_ref(tag.value, 1));
            }
        }

        pmt::pmt_t frame_sync_impl::add_reception_info(pmt::pmt_t frame_info, double first_symbol, float power, float snr) const
        {
            const double samp_rate = (double)m_bw * m_os_factor;
            frame_info = pmt::dict_add(frame_info, pmt::intern("bw"), pmt::from_long(m_bw));
            frame_info = pmt::dict_add(frame_info, pmt::intern("center_freq"), pmt::from_long(m_center_freq));
            frame_info = pmt::dict_add(frame_info, pmt::intern("snr"), pmt::from_double(snr));
            frame_info = pmt::dict_add(frame_info, pmt::intern("power"), pmt::from_double(power));
            frame_info = pmt::dict_add(frame_info, pmt::intern("first_symbol"), pmt::from_double(first_symbol - m_input_delay));
            // the clock of the transmitter makes the symbols shorter or longer, as in SFO_COMPENSATION
            frame_info = pmt::dict_add(frame_info, pmt::intern("symbol_length"), pmt::from_double((m_number_of_bins - (double)sfo_hat) * m_os_factor));
            frame_info = pmt::dict_add(frame_info, pmt::intern("samp_rate"), pmt::from_double(samp_rate));
            if (m_has_time)
                frame_info = pmt::dict_add(frame_info, pmt::intern("first_symbol_time"),
                                           time_after(m_time_seconds, m_time_fraction, (first_symbol - m_time_offset) / samp_rate));
            return frame_info;
        }

        void frame_sync_impl::noise_est_handler(pmt::pmt_t noise_est)
        {
            m_noise_est = pmt::to_double(noise_est);
        }
        void frame_sync_impl::frame_info_handler(pmt::pmt_t frame_info)
        {
            pmt::pmt_t err = pmt::string_to_symbol("error");
            const bool config_only = pmt::to_bool(pmt::dict_ref(frame_info, pmt::string_to_symbol("config_only"), pmt::PMT_F));
            const uint8_t cr = pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("cr"), err));
            if (m_impl_head && cr_is_li(cr))
            { // The start of a frame carries these parameters, see SYNC. Nothing to do once it is decoded.
                m_li_cr = cr;
                m_li_pay_len = pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("pay_len"), err));
                m_li_has_crc = pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("crc"), err));
                m_li_ldro_mode = pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("ldro_mode"), err));
                return;
            }
            if (config_only)
                return;  // start-up configuration from an implicit-header decoder; only LI uses it

            m_cr = cr;
            m_pay_len = pmt::to_double(pmt::dict_ref(frame_info, pmt::string_to_symbol("pay_len"), err));
            m_has_crc = pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("crc"), err));
            uint8_t ldro_mode = pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("ldro_mode"), err));
            m_invalid_header = pmt::to_double(pmt::dict_ref(frame_info, pmt::string_to_symbol("err"), err));

            if (m_invalid_header)
            {
                m_state = DETECT;
                symbol_cnt = 0;
                k_hat = 0;
                m_sto_frac = 0;
                m_symb_numb = 0;
            }
            else
            {
                m_ldro = use_ldro(ldro_mode);

                m_symb_numb = total_symbols(m_sf, m_cr, m_pay_len, m_has_crc, m_impl_head, m_ldro, m_legacy_sf56);
                m_received_head = true;
                frame_info = pmt::dict_add(frame_info, pmt::intern("is_header"), pmt::from_bool(false));
                frame_info = pmt::dict_add(frame_info, pmt::intern("symb_numb"), pmt::from_long(m_symb_numb));
                frame_info = pmt::dict_delete(frame_info, pmt::intern("ldro_mode"));

                frame_info = pmt::dict_add(frame_info, pmt::intern("ldro"), pmt::from_bool(m_ldro));
                if (m_symb_numb > 8) // otherwise the tag would end up on the first symbol of the next frame
                    add_item_tag(0, nitems_written(0), pmt::string_to_symbol("frame_info"), frame_info);
            }
        }

        bool frame_sync_impl::use_ldro(uint8_t ldro_mode) const
        {
            return ldro_mode == AUTO ? auto_ldro(m_sf, m_bw) : ldro_mode;
        }

        const gr_complex *frame_sync_impl::blank_pulses(const gr_complex *in, int n_samples)
        {
            // One more than the windows that this call can use, because the last one can end a few samples later. In DETECT, these
            // are all windows of the search, also with an active m_pattern: it can stop in this call.
            const int n_windows = (m_state == DETECT ? MAX_WINDOWS_PER_CALL : 1) + 1;
            const int n_before = history() - 1, window_size = m_samples_per_symbol;
            n_samples = std::min(n_samples, n_windows * window_size);
            bool copied = false;
            for (int start = 0; start + window_size <= n_samples; start += window_size)
            {
                for (const auto &pulse : m_pulse_finder.find(&in[start], window_size, m_os_factor))
                {
                    if (!copied)
                        m_blanked.assign(in - n_before, in + n_samples);
                    copied = true;
                    const auto window = m_blanked.begin() + n_before + start;
                    std::fill(window + pulse.first, window + pulse.second, 0);
                }
            }
            return copied ? &m_blanked[n_before] : in;
        }

        void frame_sync_impl::copy_input(gr_complex *dst, const gr_complex *src, uint32_t n) const
        {
            if (m_invert_iq)
                volk_32fc_conjugate_32fc(dst, src, n);
            else
                memcpy(dst, src, n * sizeof(gr_complex));
        }

        float frame_sync_impl::sfo_per_cfo() const
        {
            const float sfo = (float)m_bw / m_center_freq;
            return m_invert_iq ? -sfo : sfo;
        }

        void frame_sync_impl::set_sync_words()
        {
            m_sync_words = sync_word_symbols(m_sync_word_param, m_sf);
            // Zero stands for any value, but not a symbol that is only zero because it wraps at 2^sf
            const std::vector<uint16_t> unwrapped = sync_word_symbols(m_sync_word_param, MAX_SF);
            for (int i = 0; i < 2; i++)
                m_check_sync_words[i] = unwrapped[i] != 0;
        }

        int frame_sync_impl::symbol_distance(int from, int to) const
        {
            const int half = m_number_of_bins / 2;
            return mod(to - from + half, m_number_of_bins) - half;
        }

        void frame_sync_impl::set_sf(int sf)
        {
            m_sf = sf;
            // the windows stored so far have another length
            m_state = DETECT;
            symbol_cnt = 0;
            k_hat = 0;
            m_sto_frac = 0;

            set_sync_words();
            m_number_of_bins = (uint32_t)(1u << m_sf);
            m_samples_per_symbol = m_number_of_bins * m_os_factor;
            additional_symbol_samp.resize(2 * m_samples_per_symbol);
            m_upchirp.resize(m_number_of_bins);
            m_downchirp.resize(m_number_of_bins);
            preamble_upchirps.resize(m_preamb_len * m_number_of_bins);
            preamble_raw_up.resize((m_preamb_len + 3) * m_samples_per_symbol);
            CFO_frac_correc.resize(m_number_of_bins);
            CFO_SFO_frac_correc.resize(m_number_of_bins);
            symb_corr.resize(m_number_of_bins);
            in_down.resize(m_number_of_bins);
            preamble_raw.resize(m_preamb_len * m_number_of_bins);
            net_id_samp.resize(m_samples_per_symbol * 2.5); // we should be able to move up to one quarter of symbol in each direction
            build_ref_chirps(&m_upchirp[0], &m_downchirp[0], m_sf);
            init_window_powers();
            configure_patterns();

            init_fft();
            set_output_multiple(m_number_of_bins);
        }

        int frame_sync_impl::general_work(int noutput_items,
                                          gr_vector_int &ninput_items,
                                          gr_vector_const_void_star &input_items,
                                          gr_vector_void_star &output_items)
        {
            const int n_before = history() - 1;
            const gr_complex *in = (const gr_complex *)input_items[0] + n_before;
            const gr_complex *unfiltered = input_items.size() > 1 ? (const gr_complex *)input_items[1] + n_before : nullptr;
            gr_complex *out = (gr_complex *)output_items[0];
            int items_to_output = 0;

            ninput_items[0] -= n_before;
            if (unfiltered)
            { // use only samples that are there in both inputs
                ninput_items[1] -= n_before;
                ninput_items[0] = std::min(ninput_items[0], ninput_items[1] - m_filter.length());
            }

            // check if there is enough space in the output buffer
            if ((uint32_t)noutput_items < m_number_of_bins)
            {
                return 0;
            }

            float *sync_log_out = NULL;
            if (output_items.size() == 2)
            {
                sync_log_out = (float *)output_items[1];
                m_should_log = true;
            }
            else
                m_should_log = false;

            // A new_frame tag can change the spreading factor at any sample. The samples from there on belong to the next frame.
            int items_to_new_sf = std::numeric_limits<int>::max();
            std::vector<tag_t> tags;
            get_tags_in_window(tags, 0, 0, ninput_items[0], pmt::string_to_symbol("new_frame"));
            for (size_t i = 0; i < tags.size(); i++)
            {
                if (i > 0 && tags[i].offset == tags[i - 1].offset)
                    continue; // only the first one of a sample counts

                pmt::pmt_t err = pmt::string_to_symbol("error");
                const int sf = pmt::to_long(pmt::dict_ref(tags[i].value, pmt::string_to_symbol("sf"), err));
                if (sf == m_sf) // no change, or the tag came already when no input was consumed
                    continue;

                items_to_new_sf = tags[i].offset - nitems_read(0);
                if (m_state == SFO_COMPENSATION) // the next blocks need all symbols of a frame, see below
                    break;
                if (items_to_new_sf == 0)
                {
                    set_sf(sf);
                    return 0; // the next call has enough input for a symbol of this length
                }
                if (items_to_new_sf < (int)m_samples_per_symbol)
                { // too short for a symbol
                    read_time_tags(items_to_new_sf);
                    consume_each(items_to_new_sf);
                    return 0;
                }
                break;
            }

            if (m_state != SFO_COMPENSATION) // in the symbols of the frame, fft_demod does this
                in = blank_pulses(in, ninput_items[0]);
            downsample(in);

            if (m_use_carriers && (m_state == SYNC || m_pattern.is_active()))
                store_unfiltered(unfiltered);
            if (m_pattern.is_active() && is_pattern_end(in))
            {
                m_pattern.stop();
                m_pattern_found = true;
                if (m_state != SYNC || symbol_cnt != QUARTER_DOWN || m_pattern_state.carrier_found)
                    resume_at_pattern_end();
            }

            switch (m_state)
            {
            case DETECT:
            {
                // A call costs more than a window of a low spreading factor, so search all windows that are there, up to a limit.
                // m_pattern takes one window per call.
                const int available = std::min(ninput_items[0] - 2 * m_os_factor, items_to_new_sf);
                int searched = 0; // samples of the windows without a preamble
                int peak = detect_preamble(in);
                for (int i = 1; peak == -1 && i < MAX_WINDOWS_PER_CALL && !m_pattern.is_active() &&
                                available - searched >= 2 * (int)m_samples_per_symbol; i++)
                {
                    searched += m_samples_per_symbol;
                    downsample(&in[searched]);
                    peak = detect_preamble(&in[searched]);
                }

                if (peak != -1)
                {
                    take_windows();
                    if (m_use_carriers)
                        store_unfiltered(unfiltered, searched);
                    additional_upchirps = 0;
                    m_state = SYNC;
                    symbol_cnt = 0;
                    m_pattern.stop();
                    m_pattern_found = false;
                    cfo_frac_sto_frac_est = false;
                    up_val = 0;
                    k_hat = peak;
                    // the quarter of a symbol before the next window; it can start in the previous one, which is not in the input any more
                    memcpy(&net_id_samp[0], &preamble_raw_up[raw_up_index(0) - m_samples_per_symbol / 4], m_samples_per_symbol / 4 * sizeof(gr_complex));

                    // perform the coarse synchronization
                    items_to_consume = searched + m_os_factor * ((int)(m_number_of_bins - k_hat));
                }
                else
                    items_to_consume = searched + m_samples_per_symbol;
                items_to_output = 0;
                break;
            }
            case SYNC:
            {
                items_to_output = 0;
                if (!cfo_frac_sto_frac_est)
                {
                    m_cfo_frac = estimate_CFO_frac_Bernier(&preamble_raw[m_number_of_bins - k_hat]);
                    m_sto_frac = estimate_STO_frac();
                    // create correction vector
                    for (uint32_t n = 0; n < m_number_of_bins; n++)
                    {
                        CFO_frac_correc[n] = gr_expj(-2 * M_PI * m_cfo_frac / m_number_of_bins * n);
                    }
                    cfo_frac_sto_frac_est = true;
                    start_pattern();
                    if (m_pattern.is_active())
                        is_pattern_end(in); // adds the first window
                }
                items_to_consume = m_samples_per_symbol;
                // apply cfo correction
                volk_32fc_x2_multiply_32fc(&symb_corr[0], &in_down[0], &CFO_frac_correc[0], m_number_of_bins);

                bin_idx = get_symbol_val(&symb_corr[0], &m_downchirp[0]);
                if (symbol_cnt == NET_ID2 && is_preamble_continued())
                { // the window before was an upchirp too, but another signal moved its highest bin
                    count_additional_upchirp();
                    memcpy(&net_id_samp[0], &net_id_samp[m_samples_per_symbol], m_samples_per_symbol / 4 * sizeof(gr_complex)); // its last quarter
                    symbol_cnt = NET_ID1;
                }
                const int n_net_ids = symbol_cnt == NET_ID1 ? net_ids_counted_as_upchirps() : 0;
                if (n_net_ids > 0)
                { // go on as if they had been recognized
                    copy_input(&preamble_raw_up[raw_up_index(additional_upchirps)], &in[0], m_samples_per_symbol + m_os_factor);
                    memcpy(&net_id_samp[0], &preamble_raw_up[raw_up_index(additional_upchirps - n_net_ids) - m_samples_per_symbol / 4],
                           (n_net_ids * m_samples_per_symbol + m_samples_per_symbol / 4) * sizeof(gr_complex));
                    additional_upchirps = std::max(additional_upchirps - n_net_ids, 0);
                    symbol_cnt = n_net_ids == 1 ? NET_ID2 : DOWNCHIRP1;
                }
                // Noise, or another sync word: its first network identifier is the second one here, or its downchirps and the symbols
                // after them were taken for the network identifiers, and the header is here instead of the downchirps. The limit
                // of 2 keeps weak frames, where the downchirp can be a bit lower than the highest noise.
                // After a false detection, end here to have enough upchirps left for the detection of the preamble.
                if (is_other_preamble() ||
                    (is_first_net_id_upchirp() && (symbol_cnt == DOWNCHIRP1 || symbol_cnt == DOWNCHIRP2) && !is_downchirp()) ||
                    (symbol_cnt == DOWNCHIRP2 && !is_downchirp(2)))
                {
                    m_state = DETECT;
                    symbol_cnt = 0;
                    k_hat = 0;
                    m_sto_frac = 0;
                    break;
                }
                switch (symbol_cnt)
                {
                case NET_ID1:
                {
                    const int up_off = symbol_distance(0, bin_idx);
                    if (is_upchirp(bin_idx))
                    { // look for additional upchirps
                        if (additional_upchirps > 0) // the first one was sampled before the estimation of sto_frac
                            up_val = up_off;
                        copy_input(&net_id_samp[0], &in[m_samples_per_symbol * 3 / 4], m_samples_per_symbol / 4);
                        count_additional_upchirp();
                        // one chip more than the window, for the fractional STO
                        copy_input(&preamble_raw_up[raw_up_index(additional_upchirps - 1)], &in[0], m_samples_per_symbol + m_os_factor);
                    }
                    else
                    { // network identifier 1 correct or off by one
                        symbol_cnt = NET_ID2;
                        copy_input(&net_id_samp[0.25 * m_samples_per_symbol], &in[0], m_samples_per_symbol);
                        copy_input(&preamble_raw_up[raw_up_index(additional_upchirps)], &in[0], m_samples_per_symbol + m_os_factor);
                        net_ids[0] = bin_idx;
                    }
                    break;
                }
                case NET_ID2:
                {

                    symbol_cnt = DOWNCHIRP1;
                    copy_input(&net_id_samp[1.25 * m_samples_per_symbol], &in[0], (m_number_of_bins + 1) * m_os_factor);
                    net_ids[1] = bin_idx;

                    break;
                }
                case DOWNCHIRP1:
                {
                    copy_input(&net_id_samp[2.25 * m_samples_per_symbol], &in[0], 0.25 * m_samples_per_symbol);
                    get_symbol_val(&symb_corr[0], &m_upchirp[0]);
                    m_down_mean = normalized_powers(&m_down_powers[0]);
                    symbol_cnt = DOWNCHIRP2;
                    break;
                }
                case DOWNCHIRP2:
                {
                    // noise or another signal can have the highest bin in one of the two downchirps
                    std::vector<float> power(m_number_of_bins), sum(m_number_of_bins);
                    get_symbol_val(&symb_corr[0], &m_upchirp[0]);
                    const float mean = normalized_powers(&power[0]);
                    volk_32f_x2_add_32f(&sum[0], &power[0], &m_down_powers[0], m_number_of_bins);
                    down_val = std::max_element(sum.begin(), sum.end()) - sum.begin();
                    m_downchirp_power = (m_down_mean * m_down_powers[down_val] + mean * power[down_val]) / 2;
                    m_downchirp_peak = std::min(m_down_powers[down_val], power[down_val]);
                    copy_input(&additional_symbol_samp[0], &in[0], m_samples_per_symbol);
                    symbol_cnt = QUARTER_DOWN;
                    break;
                }
                case QUARTER_DOWN:
                {
                    copy_input(&additional_symbol_samp[m_samples_per_symbol], &in[0], m_samples_per_symbol);
                    // The CFO moves upchirps and downchirps in the same direction, the STO in opposite ones.
                    const int down = (uint32_t)down_val < m_number_of_bins / 2 ? down_val : down_val - (int)m_number_of_bins;
                    // The clock offset changes the STO in the 4 symbols between the two values.
                    const float sto_drift = 4 * (down / 2.0f + m_cfo_frac) * sfo_per_cfo();
                    m_cfo_int = my_roundf((down + up_val + sto_drift) / 2);

                    // correct STOint and CFOint in the preamble upchirps
                    std::rotate(preamble_upchirps.begin(), preamble_upchirps.begin() + mod(m_cfo_int, m_number_of_bins), preamble_upchirps.end());

                    std::vector<gr_complex> CFO_int_correc;
                    CFO_int_correc.resize((m_n_up_req + additional_upchirps) * m_number_of_bins);
                    for (uint32_t n = 0; n < (m_n_up_req + additional_upchirps) * m_number_of_bins; n++)
                    {
                        CFO_int_correc[n] = gr_expj(-2 * M_PI * (m_cfo_int) / m_number_of_bins * n);
                    }

                    volk_32fc_x2_multiply_32fc(&preamble_upchirps[0], &preamble_upchirps[0], &CFO_int_correc[0], up_symb_to_use * m_number_of_bins);

                    // correct SFO in the preamble upchirps

                    sfo_hat = (m_cfo_int + m_cfo_frac) * sfo_per_cfo();
                    double clk_off = sfo_hat / m_number_of_bins;
                    double fs = m_bw;
                    double fs_p = m_bw * (1 - clk_off);
                    int N = m_number_of_bins;
                    std::vector<gr_complex> sfo_corr_vect;
                    sfo_corr_vect.resize((m_n_up_req + additional_upchirps) * m_number_of_bins, 0);
                    for (uint32_t n = 0; n < (m_n_up_req + additional_upchirps) * m_number_of_bins; n++)
                    {
                        sfo_corr_vect[n] = gr_expj(-2 * M_PI * (pow(mod(n, N), 2) / 2 / N * (m_bw / fs_p * m_bw / fs_p - m_bw / fs * m_bw / fs) + (std::floor((float)n / N) * (m_bw / fs_p * m_bw / fs_p - m_bw / fs_p) + m_bw / 2 * (1 / fs - 1 / fs_p)) * mod(n, N)));
                    }

                    volk_32fc_x2_multiply_32fc(&preamble_upchirps[0], &preamble_upchirps[0], &sfo_corr_vect[0], up_symb_to_use * m_number_of_bins);

                    float tmp_sto_frac = estimate_STO_frac(); // better estimation of sto_frac in the beginning of the upchirps
                    float diff_sto_frac = m_sto_frac - tmp_sto_frac;

                    if (abs(diff_sto_frac) <= float(m_os_factor - 1) / m_os_factor) // avoid introducing off-by-one errors by estimating fine_sto=-0.499 , rough_sto=0.499
                        m_sto_frac = tmp_sto_frac;

                    // get SNR estimate from preamble
                    // downsample preab_raw
                    std::vector<gr_complex> corr_preamb;
                    corr_preamb.resize((m_n_up_req + additional_upchirps) * m_number_of_bins, 0);
                    // apply sto correction
                    for (uint32_t i = 0; i < (m_n_up_req + additional_upchirps) * m_number_of_bins; i++)
                    {
                        corr_preamb[i] = preamble_raw_up[m_os_factor * (m_number_of_bins - k_hat + i) - int(my_roundf(m_os_factor * m_sto_frac))];
                    }
                    std::rotate(corr_preamb.begin(), corr_preamb.begin() + mod(m_cfo_int, m_number_of_bins), corr_preamb.end());
                    // apply cfo correction
                    volk_32fc_x2_multiply_32fc(&corr_preamb[0], &corr_preamb[0], &CFO_int_correc[0], (m_n_up_req + additional_upchirps) * m_number_of_bins);
                    for (int i = 0; i < (m_n_up_req + additional_upchirps); i++)
                    {
                        volk_32fc_x2_multiply_32fc(&corr_preamb[m_number_of_bins * i], &corr_preamb[m_number_of_bins * i], &CFO_frac_correc[0], m_number_of_bins);
                    }

                    // //apply sfo correction
                    volk_32fc_x2_multiply_32fc(&corr_preamb[0], &corr_preamb[0], &sfo_corr_vect[0], (m_n_up_req + additional_upchirps) * m_number_of_bins);

                    // the estimates above are from the first upchirps, now use all of them; the last symbol is network identifier 1
                    refine_frac_offsets(&corr_preamb[0], m_n_up_req + additional_upchirps - 1);

                    float power_est, snr_est;
                    // with a negative offset, corr_preamb begins one symbol later
                    estimate_level(&corr_preamb[0], m_n_up_req + additional_upchirps - (m_cfo_int < 0 ? 2 : 1), power_est, snr_est);

                    // update sto_frac to its value at the beginning of the net id
                    m_sto_frac += sfo_hat * m_preamb_len;
                    // ensure that m_sto_frac is in [-0.5,0.5]
                    if (abs(m_sto_frac) > 0.5)
                    {
                        m_sto_frac = m_sto_frac + (m_sto_frac > 0 ? -1 : 1);
                    }
                    // decim net id according to new sto_frac and sto int
                    std::vector<gr_complex> net_ids_samp_dec;
                    net_ids_samp_dec.resize(2 * m_number_of_bins, 0);
                    // start_off gives the offset in the net_id_samp vector required to be aligned in time (CFOint is equivalent to STOint since upchirp_val was forced to 0)
                    int start_off = (int)m_os_factor / 2 - (my_roundf(m_sto_frac * m_os_factor)) + m_os_factor * (.25 * m_number_of_bins + m_cfo_int);
                    // A large integer CFO/STO estimate (e.g. on a false or badly detected preamble) can move the
                    // net ID window outside the buffered samples; such a detection is rejected.
                    bool net_id_in_buffer = start_off >= 0 &&
                        start_off + (2 * m_number_of_bins - 1) * m_os_factor < net_id_samp.size();
                    int netid1 = 0;
                    int netid2 = 0;
                    bool too_weak = false;
                    bool is_other_sync_word = false;
                    if (net_id_in_buffer)
                    {
                        for (uint32_t i = 0; i < m_number_of_bins * 2; i++)
                        {
                            net_ids_samp_dec[i] = net_id_samp[start_off + i * m_os_factor];
                        }
                        volk_32fc_x2_multiply_32fc(&net_ids_samp_dec[0], &net_ids_samp_dec[0], &CFO_int_correc[0], 2 * m_number_of_bins);

                        // correct CFO_frac in the network ids
                        volk_32fc_x2_multiply_32fc(&net_ids_samp_dec[0], &net_ids_samp_dec[0], &CFO_frac_correc[0], m_number_of_bins);
                        volk_32fc_x2_multiply_32fc(&net_ids_samp_dec[m_number_of_bins], &net_ids_samp_dec[m_number_of_bins], &CFO_frac_correc[0], m_number_of_bins);

                        std::vector<float> power(m_number_of_bins);
                        netid1 = get_symbol_val(&net_ids_samp_dec[0], &m_downchirp[0]);
                        const float net_id_1_power = bin_power(netid1);
                        normalized_powers(&power[0]);
                        const float net_id_1_peak = power[mod(netid1, m_number_of_bins)];
                        netid2 = get_symbol_val(&net_ids_samp_dec[m_number_of_bins], &m_downchirp[0]);
                        const float net_id_2_power = bin_power(netid2);
                        normalized_powers(&power[0]);
                        const float net_id_2_peak = power[mod(netid2, m_number_of_bins)];

                        // The last symbol is network identifier 1. After a false detection at the end of another frame, only one of
                        // the others can be a symbol of it, and the rest is noise.
                        const int n_upchirps = m_n_up_req + additional_upchirps - 1;
                        float highest_peak;
                        const std::vector<float> powers = upchirp_powers(&corr_preamb[0], n_upchirps, highest_peak);
                        const float median = (powers[(n_upchirps - 1) / 2] + powers[n_upchirps / 2]) / 2;
                        const float min_power = MIN_SYNC_POWER * powers.back();

                        const bool is_id_1 = m_check_sync_words[0] && abs(symbol_distance(m_sync_words[0], netid1)) <= 2;
                        const bool is_id_2 = m_check_sync_words[1] && abs(symbol_distance(m_sync_words[1], netid2)) <= 2;
                        int offset;
                        if (m_check_sync_words[0] && m_check_sync_words[1])
                            is_other_sync_word = fits_other_sync_word(&net_ids_samp_dec[0], n_upchirps, offset);
                        if (m_pattern_found)
                        { // Noise can still have the highest bin.
                            if (!is_id_1 || !is_id_2 || abs(symbol_distance(netid1 - m_sync_words[0], netid2 - m_sync_words[1])) > 1)
                            {
                                netid1 = mod(m_sync_words[0] + offset, m_number_of_bins);
                                netid2 = mod(m_sync_words[1] + offset, m_number_of_bins);
                            }
                        }
                        // noise or another signal can have the highest bin
                        else if (m_check_sync_words[0] && m_check_sync_words[1] && !(is_id_1 && is_id_2) &&
                            find_disturbed_net_ids(&net_ids_samp_dec[0], std::max(MIN_NET_ID_POWER * median, min_power), MIN_NET_ID_SUM, powers.back(), offset))
                        {
                            netid1 = mod(m_sync_words[0] + offset, m_number_of_bins);
                            netid2 = mod(m_sync_words[1] + offset, m_number_of_bins);
                        }
                        // the noise after another frame can have the right values, too
                        else if (m_check_sync_words[0])
                            too_weak = net_id_1_power < min_power || (is_id_1 && m_check_sync_words[1] && net_id_2_power < min_power);
                        if (abs(symbol_distance(m_sync_words[0], netid1)) > 2)
                            is_other_sync_word = false; // rejected below, or one symbol off
                        too_weak |= !m_pattern_found && m_downchirp_power < min_power;
                        // When the gain of the receiver falls during the preamble, all these symbols are weak, but still stand out
                        // from the noise and other signals, which fall as well. Next to a strong signal with another spreading
                        // factor, the upchirps don't stand out much either.
                        const float min_peak = std::min(MIN_SYNC_PEAK, MIN_SYNC_PEAK_RATIO * highest_peak);
                        if (std::min({net_id_1_peak, net_id_2_peak, m_downchirp_peak}) >= min_peak)
                            too_weak = false;
                    }
                    one_symbol_off = 0;

                    if (!net_id_in_buffer || too_weak || is_other_sync_word)
                    {
                        m_state = DETECT;
                        symbol_cnt = 0;
                        items_to_output = 0;
                        k_hat = 0;
                        m_sto_frac = 0;
                        items_to_consume = 0;
                    }
                    else if (!m_check_sync_words[0]) { // match netid1 only if requested
                        items_to_consume = 0;
                        m_state = SFO_COMPENSATION;
                        frame_cnt++;
                        std::cout << "netid1 is " << netid1 << ", netid2 is " << netid2 <<
                            ", check skipped" << std::endl;
                    }
                    else if (abs(symbol_distance(m_sync_words[0], netid1)) > 2) // wrong id 1, (we allow an offset of 2)
                    {

                        // check if we are in fact checking the second net ID and that the first one was considered as a preamble upchirp
                        if (abs(symbol_distance(m_sync_words[1], netid1)) <= 2)
                        {
                            net_id_off = symbol_distance(m_sync_words[1], netid1);
                            for (int i = m_preamb_len - 2; i < (m_n_up_req + additional_upchirps); i++)
                            {
                                if (mod(get_symbol_val(&corr_preamb[i * m_number_of_bins], &m_downchirp[0]) + net_id_off, m_number_of_bins) == m_sync_words[0]) // found the first netID
                                {
                                    one_symbol_off = 1;
                                    if (net_id_off != 0 && abs(net_id_off) > 1)
                                        std::cout << RED << "[frame_sync_impl.cc] net id offset >1: " << net_id_off << RESET << std::endl;
                                    if (m_should_log)
                                        off_by_one_id = net_id_off != 0;
                                    items_to_consume = -m_os_factor * net_id_off;
                                    // the first symbol was mistaken for the end of the downchirp. we should correct and output it.
                                    // It is always from the first input, but the first block has enough redundancy.

                                    int start_off = (int)m_os_factor / 2 - my_roundf(m_sto_frac * m_os_factor) + m_os_factor * (0.25 * m_number_of_bins + m_cfo_int);
                                    if (fine_sync_symbols(m_sf, m_legacy_sf56))
                                    {
                                        items_to_output = 0;  // that symbol is the first fine-synchronisation symbol
                                    }
                                    else
                                    {
                                        for (int i = start_off; i < 1.25 * m_samples_per_symbol; i += m_os_factor)
                                        {

                                            out[int((i - start_off) / m_os_factor)] = additional_symbol_samp[i];
                                        }
                                        items_to_output = m_number_of_bins;
                                    }
                                    m_state = SFO_COMPENSATION;
                                    symbol_cnt = 1;
                                    frame_cnt++;
                                }
                            }
                            if (!one_symbol_off)
                            {
                                m_state = DETECT;
                                symbol_cnt = 0;
                                items_to_output = 0;
                                k_hat = 0;
                                m_sto_frac = 0;
                                items_to_consume = 0;
                            }
                        }
                        else
                        {
                            m_state = DETECT;
                            symbol_cnt = 0;
                            items_to_output = 0;
                            k_hat = 0;
                            m_sto_frac = 0;
                            items_to_consume = 0;
                        }
                    }
                    else // net ID 1 valid
                    {
                        net_id_off = symbol_distance(m_sync_words[0], netid1);
                        // When the carrier drifts and its offset is about half a bin, the second id can be one off from the first
                        const int net_id_drift = m_check_sync_words[1] ? symbol_distance(m_sync_words[1], netid2 - net_id_off) : 0;
                        if (abs(net_id_drift) > 1) // wrong id 2
                        {
                            m_state = DETECT;
                            symbol_cnt = 0;
                            items_to_output = 0;
                            k_hat = 0;
                            m_sto_frac = 0;
                            items_to_consume = 0;
                        }
                        else
                        {
                            net_id_off += net_id_drift; // the second id is closer to the payload
                            if (net_id_off != 0 && abs(net_id_off) > 1)
                                std::cout << RED << "[frame_sync_impl.cc] net id offset >1: " << net_id_off << RESET << std::endl;
                            if (m_should_log)
                                off_by_one_id = net_id_off != 0;
                            items_to_consume = -m_os_factor * net_id_off;
                            m_state = SFO_COMPENSATION;
                            frame_cnt++;
                            if (!m_check_sync_words[1])
                                std::cout << "netid2 is " << netid2 << std::endl;
                        }
                    }
                    m_pattern_found = false;
                    if (m_state != DETECT)
                    {
                        m_pattern.stop();
                        // update sto_frac to its value at the payload beginning
                        m_sto_frac += sfo_hat * 4.25;
                        sfo_cum = ((m_sto_frac * m_os_factor) - my_roundf(m_sto_frac * m_os_factor)) / m_os_factor;

                        pmt::pmt_t frame_info = pmt::make_dict();
                        frame_info = pmt::dict_add(frame_info, pmt::intern("is_header"), pmt::from_bool(true));
                        frame_info = pmt::dict_add(frame_info, pmt::intern("cfo_int"), pmt::mp((long)m_cfo_int));
                        frame_info = pmt::dict_add(frame_info, pmt::intern("cfo_frac"), pmt::mp((float)m_cfo_frac));
                        frame_info = pmt::dict_add(frame_info, pmt::intern("sf"), pmt::mp((long)m_sf));
                        frame_info = pmt::dict_add(frame_info, pmt::intern("legacy_sf56"), pmt::from_bool(m_legacy_sf56));
                        frame_info = pmt::dict_add(frame_info, pmt::intern("impl_head"), pmt::from_bool(m_impl_head));

                        m_li_frame = cr_is_li(m_li_cr);
                        if (m_li_frame)
                        {
                            // Without explicit header, the whole frame is one block; the downstream blocks read these keys.
                            m_ldro = use_ldro(m_li_ldro_mode);
                            m_symb_numb = total_symbols(m_sf, m_li_cr, m_li_pay_len, m_li_has_crc, true, m_ldro, m_legacy_sf56);
                            frame_info = pmt::dict_add(frame_info, pmt::intern("cr"), pmt::from_long(m_li_cr));
                            frame_info = pmt::dict_add(frame_info, pmt::intern("pay_len"), pmt::from_long(m_li_pay_len));
                            frame_info = pmt::dict_add(frame_info, pmt::intern("crc"), pmt::from_long(m_li_has_crc));
                            frame_info = pmt::dict_add(frame_info, pmt::intern("symb_numb"), pmt::from_long(m_symb_numb));
                            frame_info = pmt::dict_add(frame_info, pmt::intern("ldro"), pmt::from_bool(m_ldro));
                        }

                        m_received_head = m_li_frame;  // these frames don't wait for the header decoder
                        items_to_consume += m_samples_per_symbol / 4 + m_os_factor * m_cfo_int;
                        m_fine_sync_left = fine_sync_symbols(m_sf, m_legacy_sf56);
                        symbol_cnt = 0;
                        if (one_symbol_off)
                        { // the first symbol after the SFD is already used
                            if (m_fine_sync_left)
                                m_fine_sync_left--;
                            else
                                symbol_cnt = 1;
                        }
                        float snr_est2 = 0;

                        if (m_should_log)
                        {
                            // estimate SNR

                            for (int i = 0; i < up_symb_to_use; i++)
                            {
                                snr_est2 += determine_snr(&preamble_upchirps[i * m_number_of_bins]);
                            }
                            snr_est2 /= up_symb_to_use;
                            float cfo_log = (m_cfo_int + m_cfo_frac) * (m_invert_iq ? -1 : 1);
                            float sto_log = k_hat - m_cfo_int + m_sto_frac;
                            float srn_log = snr_est;
                            float sfo_log = sfo_hat;

                            sync_log_out[0] = srn_log;
                            sync_log_out[1] = cfo_log;
                            sync_log_out[2] = sto_log;
                            sync_log_out[3] = sfo_log;
                            sync_log_out[4] = off_by_one_id;
                            produce(1, 5);
                        }
#ifdef PRINT_INFO

                        std::cout << "[frame_sync_impl.cc] " << frame_cnt << " CFO estimate: " << m_cfo_int + m_cfo_frac << ", STO estimate: " << k_hat - m_cfo_int + m_sto_frac << " snr est: " << snr_est << std::endl;
#endif
                        // The offset can be more than half a chip. Move whole chips into the read position, otherwise the first
                        // sample of each symbol would be in front of the input, where it can be overwritten already.
                        const int whole_chips = my_roundf(m_sto_frac);
                        if (items_to_consume >= (int)m_os_factor * whole_chips)
                        {
                            items_to_consume -= (int)m_os_factor * whole_chips;
                            m_sto_frac -= whole_chips;
                        }
                        m_sto_frac = std::min(m_sto_frac, 0.5f); // GNU Radio can't move the read position back

                        // Where the next calls read the first symbol, see downsample() and filter_symbol()
                        const double symbol_length = (m_number_of_bins - (double)sfo_hat) * m_os_factor;
                        double sfd_end = std::max(items_to_consume, 0) + (int)(m_os_factor / 2) - my_roundf(m_sto_frac * m_os_factor) -
                                         (double)sfo_cum * m_os_factor - (one_symbol_off ? symbol_length : 0);
                        sfd_end += (double)m_os_factor * whole_chip_error(sfd_end + m_samples_per_symbol - 1.25 * symbol_length, symbol_length);
                        const double first_symbol = nitems_read(0) + sfd_end + fine_sync_symbols(m_sf, m_legacy_sf56) * symbol_length;
                        frame_info = add_reception_info(frame_info, first_symbol, power_est, snr_est);
                        add_item_tag(0, nitems_written(0), pmt::string_to_symbol("frame_info"), frame_info);
                    }
                }
                }

                break;
            }
            case SFO_COMPENSATION:
            {
                // transmit only useful symbols (at least 8 symbol for PHY header)

                if (m_fine_sync_left > 0)
                { // fine-synchronisation symbol: consume, do not output
                    items_to_consume = m_samples_per_symbol;
                    if (abs(sfo_cum) > 1.0 / 2 / m_os_factor)
                    {
                        items_to_consume -= (-2 * signbit(sfo_cum) + 1);
                        sfo_cum -= (-2 * signbit(sfo_cum) + 1) * 1.0 / m_os_factor;
                    }
                    sfo_cum += sfo_hat;
                    items_to_output = 0;
                    m_fine_sync_left--;
                }
                else if (m_li_frame ? (uint32_t)symbol_cnt < m_symb_numb
                                    : (symbol_cnt < 8 || ((uint32_t)symbol_cnt < m_symb_numb && m_received_head)))
                {
                    // output downsampled signal (with no STO but with CFO)
                    if (unfiltered)
                        filter_symbol(&out[0], unfiltered, ninput_items[1]);
                    else
                    {
                        memcpy(&out[0], &in_down[0], m_number_of_bins * sizeof(gr_complex));
                        interpolate_symbol(&out[0], in, ninput_items[0]);
                    }
                    items_to_consume = m_samples_per_symbol;

                    //   update sfo evolution
                    if (abs(sfo_cum) > 1.0 / 2 / m_os_factor)
                    {
                        items_to_consume -= (-2 * signbit(sfo_cum) + 1);
                        sfo_cum -= (-2 * signbit(sfo_cum) + 1) * 1.0 / m_os_factor;
                    }

                    sfo_cum += sfo_hat;

                    items_to_output = m_number_of_bins;
                    symbol_cnt++;
                }
                else if (!m_received_head)
                { // Wait for the header to be decoded
                    items_to_consume = 0;
                    items_to_output = 0;
                }
                else
                {
                    m_state = DETECT;
                    symbol_cnt = 0;
                    items_to_consume = m_samples_per_symbol;
                    items_to_output = 0;
                    k_hat = 0;
                    m_sto_frac = 0;
                }
                break;
            }
            default:
            {
                std::cerr << "[LoRa sync] WARNING : No state! Shouldn't happen\n";
                break;
            }
            }
            // When the spreading factor changes before the end of a frame, its last symbols are read from the same samples again.
            items_to_consume = std::min(items_to_consume, items_to_new_sf);
            read_time_tags(items_to_consume);
            consume_each(items_to_consume);
            produce(0, items_to_output);
            return WORK_CALLED_PRODUCE;
        }
    } /* namespace lora_sdr */
} /* namespace gr */
