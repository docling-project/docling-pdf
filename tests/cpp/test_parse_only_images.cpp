// SPDX-License-Identifier: MIT
//
// A parse-only page defilters no image samples (spec §6.1, b8). An image can be drawn from a form, a tiling pattern
// (replayed or as a tiling paint), a Type3 glyph or a soft-mask group, and each of those decodes its own /XObject
// resources; an inline image comes inside whichever content stream draws it. Each case is one synthetic page,
// decoded parse-only and renderable. Parse-only: no IMAGES row holds stream data, soft mask data included, and no
// bitmap instruction holds samples, also inside soft-mask groups and tiling cells (Type3-glyph and soft-mask-group
// images never become IMAGES rows). Renderable: every bitmap instruction holds samples, so the walk does reach the
// image. The IMAGES table is the same on both.

#include <cstdlib>
#include <iostream>
#include <memory>
#include <set>
#include <string>
#include <vector>

#include <engine/docling_threaded_parser.h>

namespace
{
  int failures = 0;

  void check(bool condition, const std::string& message)
  {
    if(not condition)
      {
        std::cerr << "FAILED: " << message << std::endl;
        failures++;
      }
  }

  // 4 x 4 DeviceRGB at 8 bits, behind a filter that has to be undone.
  const std::string rgb_hex = std::string(4 * 4 * 3 * 2, 'C') + ">";
  const std::string gray_hex = std::string(4 * 4 * 2, '8') + ">";

  std::string stream(const std::string& dictionary, const std::string& payload)
  {
    return "<< " + dictionary + " /Length " + std::to_string(payload.size()) + " >>\nstream\n" + payload
      + "\nendstream";
  }

  std::string image(const std::string& extra = "")
  {
    return stream("/Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceRGB /BitsPerComponent 8"
                  " /Filter /ASCIIHexDecode" + extra, rgb_hex);
  }

  std::string soft_mask()
  {
    return stream("/Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceGray /BitsPerComponent 8"
                  " /Filter /ASCIIHexDecode", gray_hex);
  }

  const std::string inline_image = "q 100 0 0 100 0 0 cm BI /W 4 /H 4 /CS /RGB /BPC 8 /F /AHx ID " + rgb_hex + " EI Q";

  std::string type3_font(int charproc, const std::string& resources)
  {
    return "<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] /FontMatrix [0.001 0 0 0.001 0 0]"
           " /CharProcs << /a " + std::to_string(charproc) + " 0 R >>"
           " /Encoding << /Type /Encoding /Differences [97 /a] >> /FirstChar 97 /LastChar 97 /Widths [1000]"
           " /Resources << " + resources + " >> >>";
  }

  std::string tiling_pattern(int step, const std::string& cell, const std::string& resources)
  {
    return stream("/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 " + std::to_string(step)
                  + " " + std::to_string(step) + "] /XStep " + std::to_string(step) + " /YStep "
                  + std::to_string(step) + " /Resources << " + resources + " >>", cell);
  }

  struct page_case
  {
    std::string name;
    std::string content;
    std::string resources;
    std::vector<std::string> objects; // objects 5, 6, ...
  };

  // Catalog, page tree, page, content stream, then the case's objects, with a valid xref table.
  std::shared_ptr<std::string> build_pdf(const page_case& page)
  {
    std::vector<std::string> objects = {
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << " + page.resources
        + " >> /Contents 4 0 R >>",
      stream("", page.content),
    };
    objects.insert(objects.end(), page.objects.begin(), page.objects.end());

    auto out = std::make_shared<std::string>("%PDF-1.7\n");
    std::vector<std::size_t> offsets;
    for(std::size_t i = 0; i < objects.size(); i++)
      {
        offsets.push_back(out->size());
        *out += std::to_string(i + 1) + " 0 obj\n" + objects[i] + "\nendobj\n";
      }
    const std::size_t xref = out->size();
    *out += "xref\n0 " + std::to_string(objects.size() + 1) + "\n0000000000 65535 f \n";
    for(std::size_t offset : offsets)
      {
        const std::string digits = std::to_string(offset);
        *out += std::string(10 - digits.size(), '0') + digits + " 00000 n \n";
      }
    *out += "trailer\n<< /Size " + std::to_string(objects.size() + 1) + " /Root 1 0 R >>\nstartxref\n"
      + std::to_string(xref) + "\n%%EOF\n";
    return out;
  }

  // The image reached through each context; with_page_xobject also gives the page an /XObject dictionary.
  std::vector<page_case> cases()
  {
    std::vector<page_case> result;

    result.push_back({"form", "q 1 0 0 1 20 20 cm /Fm0 Do Q", "/XObject << /Fm0 5 0 R >>",
                      {stream("/Type /XObject /Subtype /Form /BBox [0 0 100 100] /Resources << /XObject << /Im0 6 0 R"
                              " >> >>", "q 100 0 0 100 0 0 cm /Im0 Do Q"),
                       image(" /SMask 7 0 R"), soft_mask()}});

    for(bool with_page_xobject : {true, false})
      {
        const std::string suffix = with_page_xobject ? "" : ", no page-level /XObject";
        // drawn at page level, so the page has an /XObject dictionary of its own
        const std::string page_image = with_page_xobject ? "q 10 0 0 10 0 0 cm /ImP Do Q " : "";

        auto add = [&](const std::string& name, const std::string& content, std::string resources,
                       std::vector<std::string> objects)
          {
            if(with_page_xobject)
              {
                resources += " /XObject << /ImP " + std::to_string(5 + objects.size()) + " 0 R >>";
                objects.push_back(image());
              }
            result.push_back({name + suffix, page_image + content, resources, objects});
          };

        // XStep and YStep larger than the page: the cell is replayed (do_pattern_fill)
        add("replayed tiling pattern", "/Pattern cs /P0 scn 0 0 200 200 re f", "/Pattern << /P0 5 0 R >>",
            {tiling_pattern(1000, "q 100 0 0 100 0 0 cm /Im0 Do Q", "/XObject << /Im0 6 0 R >>"), image()});
        // a small step: the cell becomes a tiling paint (make_tiling_paint)
        add("tiling paint", "/Pattern cs /P0 scn 0 0 200 200 re f", "/Pattern << /P0 5 0 R >>",
            {tiling_pattern(20, "q 20 0 0 20 0 0 cm /Im0 Do Q", "/XObject << /Im0 6 0 R >>"), image()});
        add("Type3 glyph", "BT /T3 50 Tf 20 20 Td (a) Tj ET", "/Font << /T3 5 0 R >>",
            {type3_font(6, "/XObject << /Im0 7 0 R >>"),
             stream("", "1000 0 d0 q 1000 0 0 1000 0 0 cm /Im0 Do Q"), image()});
        add("soft-mask group", "/GS0 gs 0 0 1 rg 0 0 200 200 re f", "/ExtGState << /GS0 5 0 R >>",
            {"<< /Type /ExtGState /SMask << /Type /Mask /S /Luminosity /G 6 0 R >> >>",
             stream("/Type /XObject /Subtype /Form /BBox [0 0 200 200] /Group << /S /Transparency /CS /DeviceGray >>"
                    " /Resources << /XObject << /Im0 7 0 R >> >>", "q 200 0 0 200 0 0 cm /Im0 Do Q"),
             image()});
        add("inline image in a Type3 glyph", "BT /T3 50 Tf 20 20 Td (a) Tj ET", "/Font << /T3 5 0 R >>",
            {type3_font(6, ""), stream("", "1000 0 d0 q 10 0 0 10 0 0 cm " + inline_image + " Q")});
      }

    result.push_back({"inline image", "q 1 0 0 1 20 20 cm " + inline_image + " Q", "", {}});
    result.push_back({"inline image in a form", "q 1 0 0 1 20 20 cm /Fm0 Do Q", "/XObject << /Fm0 5 0 R >>",
                      {stream("/Type /XObject /Subtype /Form /BBox [0 0 100 100]", inline_image)}});
    return result;
  }

  struct bitmap_count
  {
    int with_samples = 0;
    int without_samples = 0;
  };

  // Every bitmap instruction, also those inside soft-mask groups and tiling cells.
  void count_bitmaps(const pdflib::pdf_render_instructions& instructions, bitmap_count& count,
                     std::set<const void*>& seen)
  {
    if(not seen.insert(&instructions).second) { return; }

    const auto into_mask = [&](const std::shared_ptr<pdflib::soft_mask_instruction>& mask)
      {
        if(mask) { count_bitmaps(mask->get_group(), count, seen); }
      };
    for(const auto& bitmap : instructions.get_bitmap_instructions())
      {
        (bitmap.has_data() ? count.with_samples : count.without_samples)++;
        into_mask(bitmap.get_soft_mask());
      }
    for(const auto& shape : instructions.get_shape_instructions())
      {
        into_mask(shape.get_soft_mask());
        if(shape.has_tiling_paint() and shape.get_tiling_paint().get_cell())
          {
            count_bitmaps(*shape.get_tiling_paint().get_cell(), count, seen);
          }
      }
    for(const auto& text : instructions.get_text_instructions()) { into_mask(text.get_soft_mask()); }
    for(const auto& shading : instructions.get_shading_instructions()) { into_mask(shading.get_soft_mask()); }
  }

  struct decoded
  {
    std::string images_table;
    int rows = 0;
    int rows_with_data = 0;
    bitmap_count bitmaps;
  };

  decoded decode(const page_case& page, bool renderable)
  {
    pdflib::decode_config config;
    config.keep_bitmaps = true;
    config.extract_font_programs = renderable;
    config.extract_bitmap_pixels = renderable;

    std::optional<std::string> password;
    auto document = std::make_unique<pdflib::pdf_decoder<pdflib::DOCUMENT>>();
    if(not document->process_document_from_bytesio(build_pdf(page), password))
      {
        check(false, page.name + ": the document does not load");
        return {};
      }
    auto decoder = document->make_thread_safe_page_decoder(0, false);
    decoder->decode_page(config);

    decoded result;
    result.images_table = decoder->get_page_images().get().dump();
    for(auto& row : decoder->get_page_images())
      {
        result.rows++;
        if(row.raw_stream_data or row.codec_stream_data or row.decoded_stream_data or row.soft_mask_data)
          {
            result.rows_with_data++;
          }
      }
    std::set<const void*> seen;
    count_bitmaps(decoder->get_instructions(), result.bitmaps, seen);
    return result;
  }
}

int main()
{
  loguru::g_stderr_verbosity = loguru::Verbosity_FATAL;

  nlohmann::json font_config = {{pdflib::pdf_resource<pdflib::PAGE_FONT>::RESOURCE_DIR_KEY,
                                 utils::filesystem::to_utf8(resource_utils::get_resources_dir(true))}};
  std::unordered_map<std::string, double> font_timings;
  pdflib::pdf_resource<pdflib::PAGE_FONT>::initialise(font_config, font_timings);

  for(const auto& page : cases())
    {
      const int failures_before = failures;
      const decoded parse_only = decode(page, false);
      const decoded renderable = decode(page, true);

      check(renderable.bitmaps.with_samples > 0 and renderable.bitmaps.without_samples == 0,
            page.name + ": renderable, " + std::to_string(renderable.bitmaps.with_samples) + " of "
              + std::to_string(renderable.bitmaps.with_samples + renderable.bitmaps.without_samples)
              + " bitmap instructions hold samples");
      check(parse_only.bitmaps.with_samples == 0, page.name + ": parse-only, "
              + std::to_string(parse_only.bitmaps.with_samples) + " bitmap instructions hold samples");
      const int parse_only_bitmaps = parse_only.bitmaps.with_samples + parse_only.bitmaps.without_samples;
      check(parse_only_bitmaps == renderable.bitmaps.with_samples,
            page.name + ": parse-only has " + std::to_string(parse_only_bitmaps)
              + " bitmap instructions, renderable " + std::to_string(renderable.bitmaps.with_samples));
      check(parse_only.rows_with_data == 0, page.name + ": parse-only, " + std::to_string(parse_only.rows_with_data)
              + " of " + std::to_string(parse_only.rows) + " IMAGES rows hold stream data");
      check(parse_only.images_table == renderable.images_table,
            page.name + ": the IMAGES table differs between parse-only and renderable");
      std::cout << (failures == failures_before ? "ok " : "-- ") << page.name << ": " << parse_only.rows << " rows, "
                << parse_only_bitmaps << " bitmap instructions" << std::endl;
    }

  std::cout << failures << " failures" << std::endl;
  return failures == 0 ? EXIT_SUCCESS : EXIT_FAILURE;
}
