

#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include <gnuradio/io_signature.h>
#include "whitening_impl.h"
#include "tables.h"

namespace gr
{
    namespace lora_sdr
    {

        whitening::sptr
        whitening::make(bool is_hex, bool use_length_tag, char separator, std::string length_tag_name)
        {
            return gnuradio::get_initial_sptr(new whitening_impl(is_hex, use_length_tag, separator, length_tag_name));
        }

        /*
         * The private constructor
         */
        whitening_impl::whitening_impl(bool is_hex, bool use_length_tag, char separator, std::string length_tag_name)
            : gr::sync_interpolator("whitening",
                                    gr::io_signature::make(0, 1, sizeof(uint8_t)),
                                    gr::io_signature::make(1, 1, sizeof(uint8_t)), is_hex ? 1 : 2)
        {
            m_separator = separator;
            m_file_source = false;
            m_use_length_tag = use_length_tag;
            m_length_tag_name = length_tag_name;
            m_is_hex = use_length_tag?false:is_hex;// cant use length tag if input is given as a string of hex values
            m_tag_offset = 1;

            message_port_register_in(pmt::mp("dict"));
            set_msg_handler(pmt::mp("dict"), [this](pmt::pmt_t dict)
                            { this->frame_info_handler(dict); });

            message_port_register_in(pmt::mp("msg"));
            set_msg_handler(pmt::mp("msg"), [this](pmt::pmt_t msg)
                            { this->msg_handler(msg); });   
        }

        /*
         * Our virtual destructor.
         */
        whitening_impl::~whitening_impl() {}

        void whitening_impl::msg_handler(pmt::pmt_t message)
        {
            if (m_file_source)
            {
                std::cout << RED << "Whitening can't have both input used simultaneously" << RESET << std::endl;
            }
            //  payload_str.push_back(random_string(rand()%253+2));
            // payload_str.push_back(rand()%2?"12345":"abcdefghijklmnop");
            if (!pmt::is_pair(message) || !pmt::is_u8vector(pmt::cdr(message)))
            {
                add_payload(pmt::symbol_to_string(message));
                return;
            }

            // PDU: the payload as bytes. Nothing is sent at a wrong time or in a wrong way instead of an error.
            const std::vector<uint8_t> bytes = pmt::u8vector_elements(pmt::cdr(message));
            if (bytes.empty() || bytes.size() > 255)
            {
                d_logger->warn("PDU ignored: {:d} bytes, a frame has 1 to 255", bytes.size());
                return;
            }
            pmt::pmt_t tx_time = pmt::PMT_NIL;
            if (pmt::is_dict(pmt::car(message)))
                tx_time = pmt::dict_ref(pmt::car(message), pmt::string_to_symbol("tx_time"), pmt::PMT_NIL);
            if (!pmt::is_null(tx_time))
            {
                // Python makes a long of the seconds, and of a fraction without decimals
                const auto is_whole = [](pmt::pmt_t x) { return pmt::is_uint64(x) || (pmt::is_integer(x) && pmt::to_long(x) >= 0); };
                if (!pmt::is_tuple(tx_time) || pmt::length(tx_time) != 2 || !is_whole(pmt::tuple_ref(tx_time, 0)) ||
                    !(pmt::is_real(pmt::tuple_ref(tx_time, 1)) || is_whole(pmt::tuple_ref(tx_time, 1))))
                {
                    d_logger->warn("PDU ignored: tx_time has to be a tuple of whole seconds and the fraction of a second");
                    return;
                }
                tx_time = pmt::make_tuple(pmt::from_uint64(pmt::to_uint64(pmt::tuple_ref(tx_time, 0))),
                                          pmt::from_double(pmt::to_double(pmt::tuple_ref(tx_time, 1))));
            }
            std::string payload(bytes.begin(), bytes.end());
            if (m_is_hex) // the queue contains hex digits
            {
                payload.clear();
                for (const uint8_t byte : bytes)
                {
                    payload.push_back("0123456789abcdef"[byte >> 4]);
                    payload.push_back("0123456789abcdef"[byte & 0x0F]);
                }
            }
            add_payload(payload, tx_time);
        }

        void whitening_impl::add_payload(const std::string &payload, pmt::pmt_t tx_time)
        {
            payload_str.push_back(payload);
            m_tx_times.push_back(tx_time);
        }

        void whitening_impl::frame_info_handler(pmt::pmt_t frame_info)
        {
            // std::cout<<" info "<<std::endl;

            pmt::pmt_t err = pmt::string_to_symbol("error");

            int m_cr = pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("cr"), err));
            std::cout<<m_cr<<std::endl;

            add_item_tag(0, nitems_written(0), pmt::string_to_symbol("configuration"), frame_info);

        }

        int whitening_impl::work(int noutput_items,
                                 gr_vector_const_void_star &input_items,
                                 gr_vector_void_star &output_items)
        {
            // std::lock_guard<std::mutex> lock(m_payload_mutex);
            // check if input file is used
            uint8_t *in;
            if (input_items.size())
            {
                m_file_source = true;
                in = (uint8_t *)input_items[0];
                std::string s;

                int nitem_to_process = noutput_items;
                int m_frame_len;
                if (m_use_length_tag)
                {
                    // search for tag
                    std::vector<tag_t> tags;
                    get_tags_in_window(tags, 0, 0, noutput_items, pmt::string_to_symbol(m_length_tag_name));
                    if (tags.size())
                    {
                        // process only until next tag
                        if (tags[0].offset != nitems_read(0))
                        {
                            nitem_to_process = tags[0].offset - nitems_read(0);
                        }
                        else // new frame
                        {
                            //only consider tags with a new offset value
                            if(tags[0].offset != m_tag_offset)
                            {
                                if (tags.size() >= 2)
                                {
                                    nitem_to_process = tags[1].offset - tags[0].offset;
                                }
                                m_frame_len = pmt::to_long(tags[0].value);
                                m_tag_offset = tags[0].offset;
                                m_input_byte_cnt = 0;
                                std::cout << "[whitening_impl.cc] offset "<<tags[0].offset<<" New frame of length " << m_frame_len << std::endl;
                            }
                        }
                    }
                    for (int i = 0; i < nitem_to_process; i++) // read payload
                    {
                        s.push_back(in[i]);
                        m_input_byte_cnt++;
                        if (m_input_byte_cnt == m_frame_len)
                        {
                            add_payload(s);
                        }
                    }
                }

                else
                {
                    for (int i = 0; i < noutput_items / (m_is_hex ? 1 : 2); i++) // read payload
                    {

                        if (in[i] == m_separator)
                        {
                            consume_each(sizeof(m_separator)); // consume the m_separator character
                            add_payload(s);
                            break;
                        }
                        s.push_back(in[i]);
                    }
                }
            }

            // check if too many messages queued by the message strobe source
            if (payload_str.size() >= 100 && !(payload_str.size() % 100) && !m_file_source)
            {
                std::cout << RED << payload_str.size() << " frames in waiting list. Transmitter has issue to keep up at that transmission frequency." << RESET << std::endl;
            }
            if (payload_str.size() && (uint32_t)noutput_items >= (m_is_hex ? 1 : 2) * payload_str.front().length())
            {
                uint8_t *out = (uint8_t *)output_items[0];
                if (m_is_hex)
                {
                    int len = payload_str.front().length();
                    std::string newString;
                    for (int i = 0; i < len; i += 2)
                    {
                        std::string byte = payload_str.front().substr(i, 2);
                        char chr = (char)(int)strtol(byte.c_str(), NULL, 16);
                        newString.push_back(chr);
                    }
                    payload_str.front() = newString;
                }
                pmt::pmt_t frame_len = pmt::from_long(2 * payload_str.front().length());
                add_item_tag(0, nitems_written(0), pmt::string_to_symbol("frame_len"), frame_len);

                add_item_tag(0, nitems_written(0), pmt::string_to_symbol("payload_str"), pmt::string_to_symbol(payload_str.front()));

                if (!pmt::is_null(m_tx_times.front()))
                    add_item_tag(0, nitems_written(0), pmt::string_to_symbol("tx_time"), m_tx_times.front());

                std::copy(payload_str.front().begin(), payload_str.front().end(), std::back_inserter(m_payload));

                for (unsigned int i = 0; i < m_payload.size(); i++)
                {
                    out[2 * i] = (m_payload[i] ^ whitening_seq[i]) & 0x0F;
                    out[2 * i + 1] = (m_payload[i] ^ whitening_seq[i]) >> 4;
                }
                noutput_items = 2 * m_payload.size();
                m_payload.clear();
                payload_str.erase(payload_str.begin());
                m_tx_times.erase(m_tx_times.begin());
            }
            else
                noutput_items = 0;
            return noutput_items;
        }

    } /* namespace lora */
} /* namespace gr */
