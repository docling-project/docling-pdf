//-*-C++-*-

#ifndef PDF_STATE_H
#define PDF_STATE_H

#include <cstddef>
#include <string>
#include <vector>

namespace pdflib
{

  inline bool verify_operand_count(std::vector<qpdf_stream_instruction>& instructions,
                                   std::size_t num_instr,
                                   const std::string& name)
  {
    if(instructions.size() == num_instr)
      {
        return true;
      }

    if(instructions.size() > num_instr)
      {
        const std::size_t excess = instructions.size() - num_instr;
        LOG_S(WARNING) << "#-instructions " << instructions.size()
                       << " exceeds expected value " << num_instr << " for "
                       << name;
        LOG_S(WARNING) << " => ignoring " << excess
                       << " leading operand(s)";
        instructions.erase(
          instructions.begin(),
          instructions.begin() + static_cast<std::ptrdiff_t>(excess));

        return true;
      }

    // Too few operands: one damaged operator is not a reason to drop the
    // rest of the page (a bit-flipped Flate stream leaves tokens such as
    // `Tj41.749` behind, and the `Tw` that follows arrives with nothing).
    // Skip the operator, as other readers do, and carry on.
    LOG_S(ERROR) << "#-instructions " << instructions.size()
                 << " does not match expected value " << num_instr
                 << " for PDF operation: " << name
                 << " => skipping the operator";

    return false;
  }

  enum state_type { 
    GLOBAL,
    TEXT,
    SHAPE, // formerly LINE
    GRPH,
    BITMAP
  };

  template<state_type name>
  class pdf_state
  {
  public:

    pdf_state();
    ~pdf_state();

  private:
    
  };

}

#endif
