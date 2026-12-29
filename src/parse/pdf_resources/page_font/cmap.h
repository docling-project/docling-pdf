//-*-C++-*-

#ifndef PDF_PAGE_FONT_CMAP_PARSER_H
#define PDF_PAGE_FONT_CMAP_PARSER_H

namespace pdflib
{

  class cmap_parser
  {

  public:

    cmap_parser();
    ~cmap_parser();

    cmap_value get();

    void print();

    void parse(std::vector<qpdf_stream_instruction>& instructions,
               pdf_timings& timings,
               const std::string& key_root);

  private:

    static uint32_t    to_uint32(QPDFObjectHandle handle);

    static std::string to_utf8(QPDFObjectHandle handle,
                               size_t number_of_chars);

    uint32_t    get_source(QPDFObjectHandle my_handle);
    std::string get_target(QPDFObjectHandle my_handle);

    void parse_cmap_name(std::vector<qpdf_stream_instruction>& parameters);
    void parse_cmap_type(std::vector<qpdf_stream_instruction>& parameters);

    void parse_begincodespacerange(std::vector<qpdf_stream_instruction>& parameters);
    void parse_endcodespacerange(std::vector<qpdf_stream_instruction>& parameters);

    void parse_beginbfrange(std::vector<qpdf_stream_instruction>& parameters);
    void parse_endbfrange(std::vector<qpdf_stream_instruction>& parameters);

    void parse_beginbfchar(std::vector<qpdf_stream_instruction>& parameters);
    void parse_endbfchar(std::vector<qpdf_stream_instruction>& parameters);

    void set_mapping(uint32_t          c,
                     const std::string tgt);

    void set_range(uint32_t          begin,
                   uint32_t          end,
                   const std::string tgt);

    void set_range(uint32_t                       begin,
                   uint32_t                       end,
                   const std::vector<std::string> tgt);

    // A bfrange is expanded code by code, so a corrupt bound (srcCode2 below
    // srcCode1, or a span far wider than any code space) must be rejected
    // before `end - begin + 1` wraps around and becomes a multi-gigabyte
    // reservation. Same limit as the cidrange parser in font_cid.h.
    static constexpr uint32_t max_range_length = 65536;

    static bool is_valid_range(uint32_t begin, uint32_t end);

    // Whether a source code lies in any of the CMap's codespace ranges.
    bool in_codespace(uint32_t code) const;

    // The count in front of a block is a hint, not a bound: it can be missing,
    // too large or negative. Returns how many complete entries of `entry_size`
    // operands to read: never more than the block holds, and all of them when
    // the count is missing.
    static std::size_t entries_to_read(const std::string& block, uint32_t count,
                                       std::size_t num_operands, std::size_t entry_size);

    // Helper to remove trailing null bytes from a string
    static void remove_trailing_nulls(std::string& str);

    // Helper to populate the map for a range of source codepoints.
    // Detects identity mapping when tgts.size()==1 && tgts[0]==begin (maps i -> i).
    // For non-identity, uses tgts and increments tgts.back() for each iteration.
    // An empty tgts marks every code of the range as having no Unicode.
    void populate_range_mapping(uint32_t begin, uint32_t end,
                                std::vector<uint32_t>& tgts);

  private:

    // The count of a block that states none.
    static constexpr uint32_t missing_count = 0xFFFFFFFF;

    // The text of a code whose target is the empty string `<>`: a glyph
    // without Unicode, like the other GLYPH<...> markers.
    static constexpr const char* empty_target = "GLYPH<cmap:>";

    uint32_t                      char_count;

    uint32_t                      csr_cnt;
    std::vector<std::pair<uint32_t, uint32_t>> csr_ranges;

    uint32_t                      bf_cnt;
    std::pair<uint32_t, uint32_t> bf_range;

    std::unordered_map<uint32_t, std::string> _map;

    cmap_value _cmap;

    std::unordered_map<std::string, int> unknown_operators;

    static const std::vector<std::string> known_operators;
  };

  cmap_parser::cmap_parser():
    char_count(0),
    csr_cnt(0),
    bf_cnt(0)
  {}

  cmap_parser::~cmap_parser()
  {}

  // Known CMap operators, ordered longest-first to avoid false prefix
  // matches (e.g. "begin" must not match before "beginbfrange").
  const std::vector<std::string> cmap_parser::known_operators = {
    "begincodespacerange", "endcodespacerange",
    "beginnotdefrange",    "endnotdefrange",
    "beginnotdefchar",     "endnotdefchar",
    "beginbfrange",        "endbfrange",
    "beginbfchar",         "endbfchar",
    "begincmap",           "endcmap",
    "findresource",        "defineresource",
    "usecmap",             "currentdict",
    "CMapName",            "CMapType",
    "begin",               "end",
    "dict",                "def",
    "pop",
  };

  cmap_value cmap_parser::get()
  {
    return _cmap;
  }

  void cmap_parser::print()
  {
    for(auto itr=_map.begin(); itr!=_map.end(); itr++)
      {
        LOG_S(INFO) << itr->first << "\t" << itr->second;
      }
  }

  void cmap_parser::parse(std::vector<qpdf_stream_instruction>& instructions,
                          pdf_timings& timings,
                          const std::string& key_root)
  {
    utils::timer total_timer;

    std::vector<qpdf_stream_instruction> parameters;

    for(auto& item:instructions)
      {
	//LOG_S(INFO) << item.key << ": " << item.val;

        if(item.key!="operator")
          {
            parameters.push_back(item);
          }
        else
          {
	    // Normalize: if the raw operator token starts with a known operator
	    // name AND the remaining suffix is a pure integer (e.g.
	    // "endcodespacerange60" -> operator "endcodespacerange", suffix "60"),
	    // strip the suffix so the dispatch below recognises it.
	    // The suffix integer is injected at the front of parameters so it
	    // becomes the first argument for the next operator.
	    std::string op_name   = item.val;
	    std::string op_suffix = "";
	    for(const auto& known : known_operators)
	      {
	        if(op_name.size() > known.size() &&
	           op_name.compare(0, known.size(), known) == 0)
	          {
	            std::string candidate_suffix = op_name.substr(known.size());
	            if(utils::string::is_integer(candidate_suffix))
	              {
	                op_suffix = candidate_suffix;
	                LOG_S(WARNING) << "cmap: normalizing operator '" << op_name
	                               << "' -> '" << known
	                               << "' (suffix '" << op_suffix
	                               << "' will be injected as next parameter)";
	                op_name = known;
	              }
	            break;
	          }
	      }

	    LOG_S(INFO) << item.key << ": " << op_name;

            if(op_name=="CMapName")
              {
                parse_cmap_name(parameters);
              }
            else if(op_name=="CMapType")
              {
                parse_cmap_type(parameters);
              }
            else if(op_name=="begincodespacerange")
              {
                parse_begincodespacerange(parameters);
              }
            else if(op_name=="endcodespacerange")
              {
                utils::timer op_timer;
                parse_endcodespacerange(parameters);
                timings.add_timing(key_root + pdf_timings::KEY_CMAP_PARSE_ENDCODESPACERANGE, op_timer.get_time());
              }
            else if(op_name=="beginbfrange")
              {
                parse_beginbfrange(parameters);
              }
            else if(op_name=="endbfrange")
              {
                utils::timer op_timer;
                parse_endbfrange(parameters);
                timings.add_timing(key_root + pdf_timings::KEY_CMAP_PARSE_ENDBFRANGE, op_timer.get_time());
              }
            else if(op_name=="beginbfchar")
              {
                parse_beginbfchar(parameters);
              }
            else if(op_name=="endbfchar")
              {
                utils::timer op_timer;
                parse_endbfchar(parameters);
                timings.add_timing(key_root + pdf_timings::KEY_CMAP_PARSE_ENDBFCHAR, op_timer.get_time());
              }
            else
              {
                unknown_operators[op_name]++;
                LOG_S(WARNING) << "cmap ignoring " << op_name << " operator!";
              }

            parameters.clear();

	    // If the operator had a numeric suffix (e.g. "endcodespacerange60"),
	    // inject it as the first parameter for the next operator.
	    // op_suffix is guaranteed to be a valid integer (checked via
	    // utils::is_integer above), so stoll cannot throw here.
	    if(!op_suffix.empty())
	      {
	        auto inj_obj = QPDFObjectHandle::newInteger(std::stoll(op_suffix));
	        qpdf_stream_instruction inj;
	        inj.obj = inj_obj;
	        inj.key = "integer";
	        inj.val = op_suffix;
	        parameters.insert(parameters.begin(), inj);
	        LOG_S(INFO) << "cmap: injected suffix '" << op_suffix
	                    << "' as parameter for next operator";
	      }
          }
      }

    // If identity was not set during populate_range_mapping, construct from _map
    if(not _cmap.is_identity())
      {
        _cmap = cmap_value(std::move(_map));
      }

    timings.add_timing(key_root + pdf_timings::KEY_CMAP_PARSE_TOTAL, total_timer.get_time());
  }

  uint32_t cmap_parser::to_uint32(QPDFObjectHandle handle)
  {
    std::string unparsed = handle.unparse();

    // we have a hex-string ...
    if(unparsed.size()>0 and
       unparsed.front()=='<' and
       unparsed.back()=='>')
      {
        unparsed = unparsed.substr(1, unparsed.size()-2);

        // we go from hex to number
        uint32_t result = std::stoul(unparsed, NULL, 16);
        return result;
      }
    else
      {
        uint32_t result=0;

        std::string tmp = handle.getStringValue();
        for(size_t i=0; i<tmp.size(); i+=1)
          {
            result = (result << 8) + static_cast<unsigned char>(tmp.at(i));
          }

        return result;
      }
  }

  std::string cmap_parser::to_utf8(QPDFObjectHandle handle,
                                   size_t number_of_chars)
  {
    if(not handle.isString())
      {
        std::string message = "not handle.isString()";
        LOG_S(ERROR) << message;
        throw std::logic_error(message);
      }

    std::string unparsed = handle.unparse();
    LOG_S(INFO) << " unparsed: '" << unparsed << "'";

    std::string result;

    // we have a hex-string ...
    if(unparsed.size()>0     and
       unparsed.front()=='<' and
       unparsed.back() =='>'   )
      {
        //logging_lib::info("pdf-parser") << "we have a hex-string ...\n";
        unparsed = unparsed.substr(1, unparsed.size()-2);

        std::vector<uint32_t> utf16_vec;
        for(size_t i=0; i<unparsed.size(); i+=2*number_of_chars)
          {
            std::string tmp = unparsed.substr(i, 2 * number_of_chars);
            uint32_t i32    = std::stoul(tmp, NULL, 16);
            utf16_vec.push_back(i32);
          }

        try
          {
            utf8::utf16to8(utf16_vec.begin(), utf16_vec.end(), std::back_inserter(result));

            //logging_lib::success("pdf-parser") << "SUCCES: able to parse the unicode hex-string \""
            //<< unparsed << "\" --> " << result;
          }
        catch(const utf8::invalid_utf16& e)
          {
            LOG_S(ERROR) << "Invalid UTF-16 sequence in hex-string \""
                         << unparsed << "\": " << e.what();
            result = "GLYPH<cmap:" + unparsed + ">";
          }
        catch(const utf8::exception& e)
          {
            LOG_S(ERROR) << "UTF-8 error parsing hex-string \""
                         << unparsed << "\": " << e.what();
            result = "GLYPH<cmap:" + unparsed + ">";
          }
      }
    else
      {
        std::string tmp = handle.getStringValue();

        for(size_t i=0; i<tmp.size(); i+=number_of_chars)
          {
	    uint32_t i32=0;		

            try
              {
		for(size_t j=0; j<number_of_chars and (i+j)<tmp.size(); j+=1)
		  {
		    i32 = (i32 << 8) + static_cast<unsigned char>(tmp.at(i+j));
		  }
		
                utf8::append(i32, std::back_inserter(result));
              }
            catch(const utf8::invalid_code_point& e)
              {
                LOG_S(ERROR) << "Invalid code point 0x" << std::hex << static_cast<uint32_t>(e.code_point())
                             << " in unicode string '" << tmp << "' with unparsed '" << unparsed << "'";

                result = "GLYPH<cmap:" + QUtil::hex_encode(tmp) + ">";
                break;
              }
            catch(const utf8::exception& e)
              {
                LOG_S(ERROR) << "UTF-8 error for value 0x" << std::hex << i32
                             << " in unicode string \"" << tmp << "\": " << e.what();

                result = "GLYPH<cmap:" + QUtil::hex_encode(tmp) + ">";
                break;
              }
          }

      }

    return result;
  }

  std::size_t cmap_parser::entries_to_read(const std::string& block, uint32_t count,
                                           std::size_t num_operands, std::size_t entry_size)
  {
    const std::size_t complete = num_operands / entry_size;

    if(num_operands % entry_size != 0)
      {
        LOG_S(WARNING) << block << ": ignoring an incomplete entry at the end of the block ("
                       << num_operands << " operands)";
      }

    if(count == missing_count)
      {
        return complete;
      }

    if(count != complete)
      {
        LOG_S(WARNING) << block << ": the count is " << count << ", but the block holds "
                       << complete << " complete entries";
      }

    return std::min<std::size_t>(count, complete);
  }

  void cmap_parser::remove_trailing_nulls(std::string& str)
  {
    // An empty target is not a target of nulls: it has no text at all.
    if(str.empty())
      {
        return;
      }

    // Remove only trailing null bytes (not all nulls)
    while(not str.empty() && str.back() == '\0')
      {
        str.pop_back();
      }
    // If string became empty, it was all nulls - preserve as single null
    if(str.empty())
      {
        str = std::string(1, '\0');
      }
  }

  void cmap_parser::populate_range_mapping(uint32_t begin, uint32_t end,
                                           std::vector<uint32_t>& tgts)
  {
    if(tgts.empty())
      {
        LOG_S(WARNING) << "the target of the bfrange " << begin << " to " << end
                       << " is empty: its codes have no Unicode";

        for(uint32_t i = 0; i < end - begin + 1; i++)
          {
            if(in_codespace(begin + i))
              {
                _map[begin + i] = empty_target;
              }
          }
        return;
      }

    if(begin==0 and
       end==65535 and
       csr_ranges.size()==1 and
       csr_ranges.front().first==0 and
       csr_ranges.front().second==65535 and
       tgts.size()==1 and tgts.at(0)==0)
      {
        // Identity mapping detected: cmap_value will compute UTF-8 on the fly
        LOG_S(INFO) << "identity mapping detected, using cmap_value identity mode";
        _cmap = cmap_value(true, csr_ranges.front(), {});
        return;
      }

    // Non-identity: populate _map entry by entry
    bool is_identity = (tgts.size() == 1 && tgts[0] == begin);

    LOG_S(INFO) << "populate_range_mapping: begin=" << begin << ", end=" << end
                << ", tgts.size()=" << tgts.size()
                << ", is_identity=" << is_identity;

    for(uint32_t i = 0; i < end - begin + 1; i++)
      {
        uint32_t src_codepoint = begin + i;

        if(not in_codespace(src_codepoint))
          {
            if(is_identity)
              {
                LOG_S(WARNING) << "index " << src_codepoint << " is outside the codespace ranges";
              }
            else
              {
                LOG_S(ERROR) << "index " << src_codepoint << " is outside the codespace ranges";
              }

            if(not is_identity)
              {
                tgts.back() += 1;
              }
            continue;
          }

        try
          {
	    std::string tmp;
	    {
	      tmp.reserve(16); // optional, just a hint
	      
	      if (is_identity)
		{
		  utf8::append(src_codepoint, std::back_inserter(tmp));
		}
	      else
		{
		  for (auto tgt_uint : tgts)
		    {
		      utf8::append(tgt_uint, std::back_inserter(tmp));
		    }
		}
	    }
	    LOG_S(INFO) << "size(tmp-buffer): " << tmp.size();
	    
            if(_map.count(src_codepoint) == 1)
              {
                LOG_S(WARNING) << "overwriting number c=" << src_codepoint;
              }

            if(utf8::is_valid(tmp.begin(), tmp.end()))
              {
                _map[src_codepoint] = tmp;
              }
            else
              {
                LOG_S(WARNING) << "invalid utf8 string -> iteration: " << src_codepoint;
                _map[src_codepoint] = "GLYPH<unicode:" + std::to_string(src_codepoint) + ">";
              }
          }
        catch(const std::exception& exc)
          {
            LOG_S(WARNING) << "invalid utf8 string: " << exc.what() << " -> iteration: " << src_codepoint;
            _map[src_codepoint] = "GLYPH<unicode:" + std::to_string(src_codepoint) + ">";
          }

        if(not is_identity)
          {
            tgts.back() += 1;
          }
      }
  }

  void cmap_parser::parse_cmap_name(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(WARNING) << __FUNCTION__ << ": skipping ...";
  }

  void cmap_parser::parse_cmap_type(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(WARNING) << __FUNCTION__ << ": skipping ...";
  }

  void cmap_parser::parse_begincodespacerange(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(INFO) << __FUNCTION__;

    const int num_params = 1;
    if(parameters.size()<num_params)
      {
        std::string message = "parameters.size() < " + std::to_string(num_params);
        LOG_S(ERROR) << message;

        throw std::logic_error(message);
      }
    else if(parameters.size()>num_params)
      {
        LOG_S(WARNING) << "parameters.size() > " << num_params;
      }
    
    csr_cnt = parameters[0].to_int();

    LOG_S(INFO) << __FUNCTION__ << " csr_cnt: " << csr_cnt;
  }

  void cmap_parser::parse_endcodespacerange(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(INFO) << __FUNCTION__;

    const int num_params = 2;
    if(parameters.size()<num_params)
      {
        std::string message = "parameters.size() < " + std::to_string(num_params);
        LOG_S(ERROR) << message;
        throw std::logic_error(message);
      }
    else if(parameters.size()%2!=0)
      {
        LOG_S(WARNING) << "odd number of codespace bounds, ignoring the last one";
      }

    // A block lists its ranges as low/high pairs; keep every one of them, and
    // the ranges of earlier blocks too.
    for(std::size_t i=0; i+1<parameters.size(); i+=2)
      {
        std::pair<uint32_t, uint32_t> range(cmap_parser::to_uint32(parameters[i].obj),
                                            cmap_parser::to_uint32(parameters[i+1].obj));

        LOG_S(INFO) << parameters[i].obj.unparse() << "\t" << range.first;
        LOG_S(INFO) << parameters[i+1].obj.unparse() << "\t" << range.second;

        csr_ranges.push_back(range);
      }
  }

  void cmap_parser::parse_beginbfrange(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(INFO) << __FUNCTION__;

    const int num_params = 1;
    if(parameters.size()<num_params)
      {
        LOG_S(ERROR) << __FUNCTION__ << ": the count is missing, reading every complete entry";
        bf_cnt = missing_count;
        return;
      }
    else if(parameters.size()>num_params)
      {
        LOG_S(WARNING) << "parameters.size() > " << num_params;
      }

    bf_cnt = parameters[0].to_int();
    LOG_S(INFO) << __FUNCTION__ << " bf_cnt: " << bf_cnt;
  }
  
  // The source is a character code of 1 to 4 bytes (PDF 32000-1, 9.10.3),
  // read as a big-endian number like the codespacerange bounds. It is not
  // text: decoding it as UTF-16 rejected every code in 0xD800-0xDFFF, and
  // the fallback string that came back put the mapping on the wrong code.
  uint32_t cmap_parser::get_source(QPDFObjectHandle my_handle)
  {
    return to_uint32(my_handle);
  }

  // the target is always 2 byte
  std::string cmap_parser::get_target(QPDFObjectHandle my_handle)
  {
    //for(int i=0; i<4; i++)
    //{
    //LOG_S(INFO) << __FUNCTION__ << "\t" << i << ": " << int(my_handle[i]);
    //}
    
    std::string target = to_utf8(my_handle, 2);

    //{
    //std::string _ = my_handle.getStringValue();    
    //LOG_S(INFO) << __FUNCTION__ << "\t" << _ << "\t" << _.size() << "\t" << target;
    //}
    
    return target;
  }

  void cmap_parser::parse_endbfrange(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(INFO) << __FUNCTION__;
    
    const std::size_t num_entries = entries_to_read(__FUNCTION__, bf_cnt, parameters.size(), 3);

    uint32_t source_start = 0;
    uint32_t source_end = 0;

    QPDFObjectHandle target;

    // LOG_S(ERROR) << __FUNCTION__ << "\t total cnt: " << bf_cnt;
    
    for(size_t i=0; i<num_entries; i+=1)
      {
        if(not parameters[3*i+0].obj.isString() or not parameters[3*i+1].obj.isString())
          {
            LOG_S(WARNING) << __FUNCTION__ << ": ignoring an entry whose codes are not strings";
            continue;
          }

        source_start = get_source(parameters[3*i+0].obj);
        source_end   = get_source(parameters[3*i+1].obj);
        target       =            parameters[3*i+2].obj;

        if(target.isString())
          {
	    //LOG_S(ERROR) << "source_beg: " << source_start << ", source_end: " << source_end << ": " << target;
	    
            // FIXME we probably need to fix the 2 in the to_utf8(..)
            //std::string tgt = target.getUTF8Value();
            std::string tgt = get_target(target);//to_utf8(target, 2);

	    //LOG_S(INFO) << "source_beg: " << source_start.size() << ", source_end: " << source_end.size()
	    //<< " tgt: " << tgt.size()
	    //<< " source_start==tgt: " << (source_start==tgt);

            remove_trailing_nulls(tgt);

	    //LOG_S(INFO) << "source_beg: " << source_start.size() << ", source_end: " << source_end.size()
	    //<< " tgt: " << tgt.size()
	    //<< " source_start==tgt: " << (source_start==tgt);

            set_range(source_start, source_end, tgt);
          }
        else if(target.isArray())
          {
            std::vector<QPDFObjectHandle> tgts = target.getArrayAsVector();

            std::vector<std::string> target_strs;

            for(QPDFObjectHandle tgt_: tgts)
              {
                // FIXME we probably need to fix the 2 in the to_utf8(..)
                //std::string tgt = tgt.getUTF8Value();
                std::string tgt = tgt_.isString() ? get_target(tgt_) : "";

                remove_trailing_nulls(tgt);

                target_strs.push_back(tgt.empty() ? empty_target : tgt);
              }

	    //LOG_S(INFO) << " -> source_beg: " << source_start << ", source_end: " << source_end << ": ";
	    //for(auto _:target_strs)
	    //{
	    //LOG_S(INFO) << " => " << _;
	    //}
	    
            set_range(source_start, source_end, target_strs);
          }
        else
          {
            LOG_S(ERROR) << "could not interprete the target";
          }
      }

    // An endbfrange without a beginbfrange has no entries of its own.
    bf_cnt = 0;
  }

  void cmap_parser::set_mapping(uint32_t c,
                                const std::string tgt)
  {
    //LOG_S(INFO) << __FUNCTION__ << ": " << c << " -> " << tgt;

    if(not in_codespace(c))
      {
        LOG_S(WARNING) << c << " is outside the codespace ranges";
      }

    if(_map.count(c)==1)
      {
        LOG_S(WARNING) << "overwriting number cmap[" << c << "]: " << _map.at(c) << " with " << tgt;
      }

    LOG_S(INFO) << "cmap-ind:" << c << " -> target: " << tgt;
    _map[c] = tgt;
  }

  bool cmap_parser::in_codespace(uint32_t code) const
  {
    for(const auto& range : csr_ranges)
      {
        if(range.first<=code and code<=range.second)
          {
            return true;
          }
      }
    return false;
  }

  bool cmap_parser::is_valid_range(uint32_t begin, uint32_t end)
  {
    if(begin <= end and (end - begin) < max_range_length)
      {
        return true;
      }

    LOG_S(WARNING) << "ignoring malformed bfrange: begin=" << begin
                   << ", end=" << end << " (end must be >= begin and the range at most "
                   << max_range_length << " codes)";
    return false;
  }

  void cmap_parser::set_range(uint32_t begin,
                              uint32_t end,
                              const std::string tgt)
  {
    //LOG_S(INFO) << __FUNCTION__;

    if(not is_valid_range(begin, end))
      {
        return;
      }

    //LOG_S(INFO) << __FUNCTION__ << "\t"
    //<< "beg: " << begin << ", "
    //<< "end: " << end << "\t tgt: `" << tgt << "` with size: " << tgt.size();

    // Parse target string into codepoints
    std::string mapping(tgt);
    std::vector<uint32_t> tgts;

    if(!utf8::is_valid(tgt.begin(), tgt.end()))
      {
	LOG_S(WARNING) << "tgt is not valid UTF-8 (size=" << tgt.size() << ")";
      }
    
    auto itr_tgt = tgt.begin();
    while(itr_tgt != tgt.end())
      {
	try
	  {
	    uint32_t tmp = utf8::next(itr_tgt, tgt.end());
	    tgts.push_back(tmp);
	  }
	catch (const std::exception& e)
	  {
	    LOG_S(ERROR) << "Invalid UTF-8 in tgt near offset "
			 << std::distance(tgt.begin(), itr_tgt)
			 << ": " << e.what();
	    break; // or replace with U+FFFD and advance carefully
	  }	    
      }

    //LOG_S(INFO) << __FUNCTION__ << "\t"
    //<< "len(tgts): " << tgts.size() << "\t end - begin + 1: " << (end - begin + 1);

    // Pre-reserve capacity to avoid rehashing during bulk insertions
    _map.reserve(_map.size() + (end - begin + 1));

    // New implementation with cmap_value identity detection
    populate_range_mapping(begin, end, tgts);
  }

  void cmap_parser::set_range(uint32_t begin,
                              uint32_t end,
                              const std::vector<std::string> tgt)
  {
    //LOG_S(INFO) << __FUNCTION__;

    if(not is_valid_range(begin, end))
      {
        return;
      }

    // Pre-reserve capacity to avoid rehashing during bulk insertions
    _map.reserve(_map.size() + (end - begin + 1));

    for(uint32_t i = 0; i < end - begin + 1; i++)
      {
        //assert(csr_range.first<=begin+i and begin+i<=csr_range.second);

        if(_map.count(begin+i)==1)
          {
            LOG_S(WARNING) << "overwriting number c=" << begin+i;
          }

	if(i<tgt.size())
	  {
	    // LOG_S(INFO) << "cmap-ind:" << (begin+i) << " -> target: " << tgt.at(i);
	    _map[begin + i] = tgt.at(i);
	  }
	else
	  {
	    std::stringstream ss;
	    ss << "out of bounds: " << i << " >= " << tgt.size()
	       << ", beg: " << begin
	       << ", end: " << end;  
	    
	    LOG_S(ERROR) << ss.str();
	    break;
	  }
      }
  }

  void cmap_parser::parse_beginbfchar(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(INFO) << __FUNCTION__;

    if(parameters.size()==1)
      {
        char_count = parameters[0].to_int();
      }
    else if(parameters.size()>0)
      {
        LOG_S(WARNING) << "parameters.size()>0 for parse_beginbfchar";
        char_count = parameters[0].to_int();
      }
    else
      {
        LOG_S(ERROR) << __FUNCTION__ << ": the count is missing, reading every complete entry";
        char_count = missing_count;
      }
  }

  void cmap_parser::parse_endbfchar(std::vector<qpdf_stream_instruction>& parameters)
  {
    LOG_S(INFO) << __FUNCTION__ << ": starting ...";

    const std::size_t num_entries = entries_to_read(__FUNCTION__, char_count, parameters.size(), 2);

    for(size_t i=0; i<num_entries; i++)
      {
        QPDFObjectHandle source_ = parameters[2*i+0].obj;
        QPDFObjectHandle target_ = parameters[2*i+1].obj;

        if(not source_.isString() or not target_.isString())
          {
            LOG_S(WARNING) << __FUNCTION__ << ": ignoring an entry that is not a pair of strings";
            continue;
          }

        uint32_t    source = get_source(source_);
        std::string target = get_target(target_);

        target.erase(std::remove_if(target.begin(), target.end(), [] (char x) { return x == 0; }),
                     target.end());

        set_mapping(source, target);
      }

    // An endbfchar without a beginbfchar has no entries of its own.
    char_count = 0;
  }

}

#endif
