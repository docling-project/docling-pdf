//-*-C++-*-

#ifndef QPDF_STREAM_DECODER_H
#define QPDF_STREAM_DECODER_H

#include <cstring>
#include <exception>
#include <new>
#include <stdexcept>
#include <string>
#include <vector>

#include <qpdf/Pl_String.hh>
#include <zlib.h>


namespace pdflib
{

  class qpdf_stream_decoder:
    public QPDFObjectHandle::ParserCallbacks
  {
  public:

    using instruction_consumer = void (*)(void*, qpdf_stream_instruction&);

    qpdf_stream_decoder(std::vector<qpdf_stream_instruction>& stream_);
    qpdf_stream_decoder(instruction_consumer consumer_, void* context_);

    std::size_t get_objects_delivered() const { return objects_delivered; }
    ~qpdf_stream_decoder();

    void print();

    void decode(QPDFObjectHandle& content);

    // methods used by the QPDFObjectHandle::ParserCallbacks
    ///*virtual*/ void handleObject(QPDFObjectHandle obj) override;

    void handleObject(QPDFObjectHandle obj, size_t offset, size_t len) override;
    
    void handleEOF() override;
    
  private:

    qpdf_stream_decoder();

    void        decode_each_stream(QPDFObjectHandle& contents);
    void        decode_damaged_stream(QPDFObjectHandle& content);

    // What each filter of a damaged stream yields in front of the damage.
    static std::string decode_prefix(QPDFObjectHandle& content);
    static std::string inflate_prefix(const std::string& data);
    static std::string deflate(const std::string& data);
    static std::string filter_prefix(const std::string& data,
                                     const std::string& filter,
                                     QPDFObjectHandle parms);
    static std::string undo_predictor(std::string data, QPDFObjectHandle parms);

    // Buffered delivery and immediate consumption share token normalization
    // and damaged-stream recovery. The consumer/context are borrowed only for
    // the synchronous decode call; no token reference escapes that call.
    std::vector<qpdf_stream_instruction>* stream = nullptr;
    instruction_consumer consumer = nullptr;
    void* context = nullptr;
    std::exception_ptr consumer_failure;
    std::size_t objects_delivered = 0;

    std::regex value_pattern_0;
    std::regex value_pattern_1;
    std::regex value_pattern_2;
  };

  qpdf_stream_decoder::qpdf_stream_decoder(std::vector<qpdf_stream_instruction>& stream_):
    qpdf_stream_decoder()
  {
    stream = &stream_;
  }

  qpdf_stream_decoder::qpdf_stream_decoder(instruction_consumer consumer_, void* context_):
    qpdf_stream_decoder()
  {
    if(not consumer_) { throw std::invalid_argument("missing content instruction consumer"); }
    consumer = consumer_;
    context = context_;
  }

  qpdf_stream_decoder::qpdf_stream_decoder():
    QPDFObjectHandle::ParserCallbacks(),

    value_pattern_0(R"(^(\d\.\d+)(\-\d+)$)"),
    value_pattern_1(R"(^((\-)?\d+\.\d*)(\-)(\d*)$)"), // need to deal with numbers that have random `-` in the middle 
    value_pattern_2(R"(^(\-)+((\-)\d+(\.)?(\d*))(\-)?(\d*)$)") // need to deal with numbers that have multiple `-` as start 
  {}

  qpdf_stream_decoder::~qpdf_stream_decoder()
  {}

  void qpdf_stream_decoder::print()
  {
    if(not stream) { return; }
    for(auto row:*stream)
      {
        LOG_S(INFO) << std::setw(12) << row.key << " | " << row.val;
      }
  }

  void qpdf_stream_decoder::decode(QPDFObjectHandle& content)
  {
    LOG_S(INFO) << "start decoding content-stream: " << content.getTypeName() << " -> " << content.unparse();

    if(stream) { stream->clear(); }
    objects_delivered = 0;
    consumer_failure = nullptr;

    try
      {
        QPDFObjectHandle::parseContentStream(content, this);
      }
    catch(const std::bad_alloc&)
      {
        throw;
      }
    catch(std::exception& e)
      {
        // Interpreter failures are not source corruption and must never retry.
        if(consumer_failure) { std::rethrow_exception(consumer_failure); }
        LOG_S(ERROR) << "QPDF encountered error (" << e.what() << ") during decoding";

        // QPDF runs the whole stream through its filters before it hands
        // the first token to the callbacks, so a zlib error part-way
        // through a damaged stream leaves nothing at all, although every
        // operator in front of the error inflated fine. A tokenizer error
        // instead arrives after the tokens before it, and those are kept.
        if(objects_delivered==0 and content.isArray())
          {
            decode_each_stream(content);
          }
        else if(objects_delivered==0)
          {
            decode_damaged_stream(content);
          }
      }

    LOG_S(WARNING) << "finished decoding content-stream!";
  }

  // QPDF runs every stream of an array through its filters before the first
  // token, so one damaged stream would lose all of them. Tokenize the streams
  // one by one instead: only a token that spans two streams is then lost.
  void qpdf_stream_decoder::decode_each_stream(QPDFObjectHandle& contents)
  {
    for(int i=0; i<contents.getArrayNItems(); i++)
      {
        QPDFObjectHandle item = contents.getArrayItem(i);
        if(not item.isStream())
          {
            continue;
          }

        std::size_t delivered_before = objects_delivered;
        try
          {
            QPDFObjectHandle::parseContentStream(item, this);
          }
        catch(const std::bad_alloc&)
          {
            throw;
          }
        catch(std::exception& e)
          {
            // Interpreter failures are not source corruption and must never retry.
            if(consumer_failure) { std::rethrow_exception(consumer_failure); }
            LOG_S(ERROR) << "QPDF encountered error (" << e.what()
                         << ") during decoding of content stream " << i;

            if(objects_delivered==delivered_before)
              {
                decode_damaged_stream(item);
              }
          }
      }
  }

  // Keep what was decoded before the damage: the stream is repaired in place
  // with those bytes (unfiltered) and tokenized again. QPDF itself only
  // tolerates the end-of-stream checksum mismatch (Pl_Flate), not an
  // error in the middle of the data; other readers keep the prefix.
  void qpdf_stream_decoder::decode_damaged_stream(QPDFObjectHandle& content)
  {
    if(not content.isStream())
      {
        return;
      }

    std::string prefix = decode_prefix(content);

    // The data stops at an arbitrary byte, possibly inside a token: cut
    // back to the last whitespace so the tokenizer sees whole tokens only.
    std::string::size_type cut = prefix.find_last_of(std::string(" \t\r\n\f\0", 6));
    if(cut==std::string::npos)
      {
        return;
      }
    prefix.erase(cut);

    if(prefix.empty())
      {
        return;
      }

    LOG_S(WARNING) << "damaged content stream: keeping " << prefix.size()
                   << " bytes decoded in front of the error";

    try
      {
        content.replaceStreamData(prefix,
                                  QPDFObjectHandle::newNull(),
                                  QPDFObjectHandle::newNull());

        QPDFObjectHandle::parseContentStream(content, this);
      }
    catch(const std::bad_alloc&)
      {
        throw;
      }
    catch(std::exception& e)
      {
        // Interpreter failures are not source corruption and must never retry.
        if(consumer_failure) { std::rethrow_exception(consumer_failure); }
        LOG_S(ERROR) << "QPDF encountered error (" << e.what()
                     << ") while decoding the recovered content";
      }
  }

  // The bytes that the filter chain of a damaged stream produces up to the
  // point where a filter gives up. The filters are undone one by one, because
  // qpdf's own Flate pipeline hands on its output in large blocks and would
  // drop the last one. Empty when a filter is not supported or gives nothing.
  std::string qpdf_stream_decoder::decode_prefix(QPDFObjectHandle& content)
  {
    QPDFObjectHandle dict = content.getDict();

    std::vector<QPDFObjectHandle> filters;
    QPDFObjectHandle filter = dict.getKey("/Filter");
    if(filter.isArray()) { filters = filter.getArrayAsVector(); }
    else if(filter.isName()) { filters.push_back(filter); }

    if(filters.empty())
      {
        return "";
      }

    QPDFObjectHandle parms = dict.getKey("/DecodeParms");

    std::shared_ptr<Buffer> raw = content.getRawStreamData();
    if(not raw or raw->getSize()==0)
      {
        return "";
      }
    std::string data(reinterpret_cast<const char*>(raw->getBuffer()), raw->getSize());

    for(std::size_t i=0; i<filters.size() and not data.empty(); i++)
      {
        const std::string name = filters[i].isName() ? filters[i].getName() : "";

        QPDFObjectHandle item = parms;
        if(parms.isArray())
          {
            item = static_cast<int>(i)<parms.getArrayNItems()
              ? parms.getArrayItem(static_cast<int>(i)) : QPDFObjectHandle::newNull();
          }

        if(name=="/FlateDecode" or name=="/Fl")
          {
            data = undo_predictor(inflate_prefix(data), item);
          }
        else if(name=="/LZWDecode"       or name=="/LZW" or
                name=="/ASCII85Decode"   or name=="/A85" or
                name=="/ASCIIHexDecode"  or name=="/AHx" or
                name=="/RunLengthDecode" or name=="/RL")
          {
            data = filter_prefix(data, name, item);
          }
        else
          {
            LOG_S(WARNING) << "damaged content stream: no partial decode for filter "
                           << filters[i].unparse();
            return "";
          }
      }

    return data;
  }

  // Undo one filter with qpdf and keep the output it wrote before an error.
  std::string qpdf_stream_decoder::filter_prefix(const std::string& data,
                                                 const std::string& filter,
                                                 QPDFObjectHandle parms)
  {
    // Only the integer entries matter to these filters; copying them keeps
    // the temporary document free of references to the damaged one.
    QPDFObjectHandle own_parms = QPDFObjectHandle::newNull();
    if(parms.isDictionary())
      {
        own_parms = QPDFObjectHandle::newDictionary();
        for(const std::string& key : parms.getKeys())
          {
            QPDFObjectHandle value = parms.getKey(key);
            if(value.isInteger())
              {
                own_parms.replaceKey(key, QPDFObjectHandle::newInteger(value.getIntValue()));
              }
          }
      }

    std::string out;
    Pl_String sink("damaged content stream", nullptr, out);

    try
      {
        QPDF scratch;
        scratch.setSuppressWarnings(true);
        scratch.emptyPDF();

        QPDFObjectHandle stream = QPDFObjectHandle::newStream(&scratch);
        stream.replaceStreamData(data, QPDFObjectHandle::newName(filter), own_parms);

        // Parameters that qpdf does not accept make it pass the data on undecoded.
        bool decoded = false;
        stream.pipeStreamData(&sink, &decoded, 0, qpdf_dl_specialized, true, false);
        if(not decoded)
          {
            LOG_S(WARNING) << "damaged content stream: " << filter << " cannot be undone";
            return "";
          }
      }
    catch(const std::bad_alloc&)
      {
        throw;
      }
    catch(const std::exception& e)
      {
        LOG_S(WARNING) << "damaged content stream: " << filter << " stopped after "
                       << out.size() << " bytes (" << e.what() << ")";
      }

    return out;
  }

  // Undo the predictor of inflated data that may stop inside a row. Only its
  // complete rows are used: the missing bytes of a cut row would be read as
  // differences of 0, which copies text from the row above.
  std::string qpdf_stream_decoder::undo_predictor(std::string data, QPDFObjectHandle parms)
  {
    auto parameter = [&](const char* key, long long fallback) -> long long
      {
        if(not parms.isDictionary() or not parms.getKey(key).isInteger()) { return fallback; }
        return parms.getKey(key).getIntValue();
      };

    const long long predictor = parameter("/Predictor", 1);
    if(predictor<=1)
      {
        return data;
      }

    const long long columns = parameter("/Columns", 1);
    const long long colors  = parameter("/Colors", 1);
    const long long bits    = parameter("/BitsPerComponent", 8);
    if(columns<1 or columns>(1<<24) or colors<1 or colors>64 or bits<1 or bits>16)
      {
        return "";
      }

    // a PNG row starts with a byte that names its filter
    const std::size_t row = static_cast<std::size_t>((columns*colors*bits+7)/8)
      + (predictor>=10 ? 1 : 0);
    data.resize(data.size() - data.size()%row);
    if(data.empty())
      {
        return "";
      }

    return filter_prefix(deflate(data), "/FlateDecode", parms);
  }

  std::string qpdf_stream_decoder::deflate(const std::string& data)
  {
    uLongf size = compressBound(static_cast<uLong>(data.size()));
    std::string out(size, '\0');

    if(compress2(reinterpret_cast<Bytef*>(&out[0]), &size,
                 reinterpret_cast<const Bytef*>(data.data()),
                 static_cast<uLong>(data.size()), Z_BEST_SPEED)!=Z_OK)
      {
        return "";
      }

    out.resize(size);
    return out;
  }

  // The bytes zlib produces up to the point where it gives up.
  std::string qpdf_stream_decoder::inflate_prefix(const std::string& data)
  {
    z_stream zs;
    std::memset(&zs, 0, sizeof(zs));

    if(inflateInit(&zs)!=Z_OK)
      {
        return "";
      }

    zs.next_in  = reinterpret_cast<Bytef*>(const_cast<char*>(data.data()));
    zs.avail_in = static_cast<uInt>(data.size());

    std::string out;
    std::vector<unsigned char> chunk(1<<16);

    int err = Z_OK;
    while(err==Z_OK)
      {
        zs.next_out  = chunk.data();
        zs.avail_out = static_cast<uInt>(chunk.size());

        err = inflate(&zs, Z_NO_FLUSH);

        // inflate has written what it decoded before an error too
        out.append(reinterpret_cast<const char*>(chunk.data()), chunk.size()-zs.avail_out);

        if(err==Z_OK and zs.avail_in==0 and zs.avail_out>0)
          {
            break; // the input ran out before the end-of-stream marker
          }
      }

    if(err!=Z_STREAM_END)
      {
        LOG_S(WARNING) << "damaged content stream: inflate stopped after "
                       << out.size() << " bytes (" << (zs.msg? zs.msg : zError(err)) << ")";
      }

    inflateEnd(&zs);

    return out;
  }

  /*
  void qpdf_stream_decoder::handleObject(QPDFObjectHandle obj)
  {
    LOG_S(INFO) << __FUNCTION__;

    qpdf_stream_instruction row;
    {
      row.key = obj.getTypeName();
      row.val = obj.unparse();
      row.obj = obj;

      //LOG_S(INFO) << std::setw(12) << row.key << " | " << row.val;
    }

    stream.push_back(row);
  }
  */

  void qpdf_stream_decoder::handleObject(QPDFObjectHandle obj, size_t offset, size_t len)
  {
    //LOG_S(INFO) << __FUNCTION__ << "\t offset: " << offset << ", len: " << len;

    qpdf_stream_instruction row;
    {
      row.key = obj.getTypeName();
      row.val = obj.unparse();
      row.obj = obj;

      // LOG_S(INFO) << std::setw(12) << row.key << " | " << row.val;
    }

    /*
    if(row.is_null() or row.is_array() or row.is_dict())
      {
	LOG_S(WARNING) << "null: " << row.is_null() << ", array: " << row.is_array() << ", dict: " << row.is_dict();
      }
    */

    // if the row is null, reinterprete it as an empty array. We encountered
    // this usecase for a parameter of the d operator (see Table 56) that is
    // null but in reality should be an empty array.
    if(row.is_null())
      {
	row.key = "parameter";
	row.val = "[]";
      }
    // All three regex patterns match malformed numbers containing '-' at
    // position > 0 (e.g. "1.23-45", "--123.4").  Skip the expensive regex
    // calls for the vast majority of tokens that don't have this.
    else if (row.val.find('-', 1) != std::string::npos)
      {
	std::smatch match;

	if (std::regex_match(row.val, match, value_pattern_0))
	  {
	    std::string mvalue = match[1].str();
	    LOG_S(WARNING) << "match-1: " << std::setw(12) << row.key << " | " << row.val << " => new matched value: " << mvalue;

	    double value = utils::numeric::locale_safe_stod(mvalue);

	    // Creating a real (floating-point) QPDFObjectHandle
	    QPDFObjectHandle new_obj = QPDFObjectHandle::newReal(value);

	    row.key = new_obj.getTypeName();
	    row.val = new_obj.unparse();
	    row.obj = new_obj;
	  }
	else if (std::regex_match(row.val, match, value_pattern_1))
	  {
	    std::string mvalue = match[1].str() + match[4].str();
	    LOG_S(WARNING) << "match-2: " << std::setw(12) << row.key << " | " << row.val << " => new matched value: " << mvalue;

	    double value = utils::numeric::locale_safe_stod(mvalue);

	    // Creating a real (floating-point) QPDFObjectHandle
	    QPDFObjectHandle new_obj = QPDFObjectHandle::newReal(value);

	    row.key = new_obj.getTypeName();
	    row.val = new_obj.unparse();
	    row.obj = new_obj;
	  }
	else if (std::regex_match(row.val, match, value_pattern_2))
	  {
	    std::string mvalue = match[3].str() + match[7].str();
	    LOG_S(WARNING) << "match-3: " << std::setw(12) << row.key << " | " << row.val << " => new matched value: " << mvalue;

	    double value = utils::numeric::locale_safe_stod(mvalue);

	    // Creating a real (floating-point) QPDFObjectHandle
	    QPDFObjectHandle new_obj = QPDFObjectHandle::newReal(value);

	    row.key = new_obj.getTypeName();
	    row.val = new_obj.unparse();
	    row.obj = new_obj;
	  }
      }
    
    if(stream)
      {
        stream->push_back(row);
      }
    else
      {
        try
          {
            consumer(context, row);
          }
        catch(...)
          {
            consumer_failure = std::current_exception();
            throw;
          }
      }
    ++objects_delivered;
  }

  void qpdf_stream_decoder::handleEOF()
  {
    //LOG_S(INFO) << __FUNCTION__;
  }

}

#endif
