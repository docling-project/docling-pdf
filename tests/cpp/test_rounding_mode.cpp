// SPDX-License-Identifier: MIT

// Parsing, rendering and cropping give the same result whatever the floating-point rounding mode of the calling
// thread, and leave that mode as it was. Each fixture is read once with the default mode and once with every other
// mode: the page and its eager image, made by a worker, then two renders and a crop, made on the calling thread.
//
//   rounding_mode <conformance dir>

#include <docling_pdf.hpp>

#include <cfenv>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace dp = docling_pdf;

namespace
{
  // What one reading of a document gave, by what it is: numbers for the sizes and boxes, bytes for the pixels.
  struct reading
  {
    std::map<std::string, std::vector<double>> numbers;
    std::map<std::string, std::vector<std::uint8_t>> pixels;
  };

  void keep(reading& out, const std::string& name, const dp::Image& image)
  {
    out.numbers[name + " size"] = {double(image.width()), double(image.height())};
    const auto pixels = image.pixels();
    out.pixels[name + " pixels"] = {pixels.begin(), pixels.end()};
  }

  reading read(const std::string& path)
  {
    // 1.15 is no float: the nearest one gives a 200 point page 230 pixels, the next one up gives it 231
    dp::RenderConfig eager;
    eager.scale = 1.15;
    dp::DecodeOptions options;
    options.renderable = true;
    options.eager = eager;

    dp::Parser parser({.threads = 2});
    const auto doc = parser.load(dp::Source::from_file(path));
    auto run = parser.run({dp::PageRequest::all(doc, options)});

    reading out;
    while(auto result = run.next())
      {
        const dp::Page page = result->page();
        const std::string name = "page " + std::to_string(page.number());

        const auto geometry = page.geometry();
        out.numbers[name + " geometry"] = {geometry.width, geometry.height};
        const auto words = page.cells(dp::CellKind::word_cells);
        for(const auto& column : {words.x0(), words.y0(), words.x1(), words.y1()})
          {
            auto& boxes = out.numbers[name + " word boxes"];
            boxes.insert(boxes.end(), column.begin(), column.end());
          }

        keep(out, name + " eager", page.render(1.15));
        keep(out, name + " render", page.render(1.7));
        dp::RenderConfig canvas;
        canvas.canvas_width = 333;
        keep(out, name + " canvas", page.render(canvas));
        keep(out, name + " crop", page.crop({10.3, 20.7, geometry.width / 2, geometry.height / 2}, 1.9));
      }
    return out;
  }

  template<typename T>
  int compare(const std::string& where, const std::map<std::string, std::vector<T>>& expected,
              const std::map<std::string, std::vector<T>>& actual)
  {
    int failures = 0;
    for(const auto& [name, values] : expected)
      {
        const auto found = actual.find(name);
        if(found == actual.end() or found->second != values)
          {
            std::fprintf(stderr, "FAIL %s: %s differs from the default mode\n", where.c_str(), name.c_str());
            ++failures;
          }
      }
    return failures;
  }
}

int main(int argc, char** argv)
{
  if(argc != 2)
    {
      std::fprintf(stderr, "usage: rounding_mode <conformance dir>\n");
      return 2;
    }

  const std::vector<std::pair<int, std::string>> modes = {
    {FE_UPWARD, "upward"}, {FE_DOWNWARD, "downward"}, {FE_TOWARDZERO, "toward zero"}};
  int failures = 0;
  try
    {
      for(const std::string file : {"content.pdf", "images.pdf", "rotated.pdf", "offset_crop.pdf", "pattern_image.pdf"})
        {
          const std::string path = std::string(argv[1]) + "/" + file;
          const reading expected = read(path);
          for(const auto& [mode, name] : modes)
            {
              const std::string where = file + ", " + name;
              if(std::fesetround(mode) != 0)
                {
                  std::fprintf(stderr, "FAIL %s: the mode cannot be set\n", where.c_str());
                  return 1;
                }
              const reading actual = read(path);
              const int after = std::fegetround();
              std::fesetround(FE_TONEAREST);

              if(after != mode)
                {
                  std::fprintf(stderr, "FAIL %s: the calls changed the mode\n", where.c_str());
                  ++failures;
                }
              failures += compare(where, expected.numbers, actual.numbers);
              failures += compare(where, expected.pixels, actual.pixels);
            }
        }
    }
  catch(const std::exception& exc)
    {
      std::fprintf(stderr, "FAIL %s\n", exc.what());
      return 1;
    }

  if(failures == 0) { std::puts("rounding_mode: ok"); }
  return failures == 0 ? 0 : 1;
}
