//-*-C++-*-

#ifndef PDF_PAGE_STORAGE_H
#define PDF_PAGE_STORAGE_H

#include <algorithm>
#include <map>
#include <mutex>
#include <optional>
#include <tuple>
#include <type_traits>

#include <nlohmann/json.hpp>

namespace pdflib
{
  // finalize() moves these; a user-declared destructor would turn the moves into copies.
  static_assert(std::is_nothrow_move_assignable_v<page_item<PAGE_CELLS>> and
                std::is_nothrow_move_assignable_v<page_item<PAGE_SHAPES>> and
                std::is_nothrow_move_assignable_v<page_item<PAGE_IMAGES>> and
                std::is_nothrow_move_assignable_v<page_item<PAGE_WIDGETS>> and
                std::is_nothrow_move_assignable_v<page_item<PAGE_HYPERLINKS>>);

  // What a finished page keeps (plan §8): built by pdf_decoder<PAGE>::finalize(),
  // which moves the decoded content here so that the decoder, its resources,
  // its QPDF and the one-page buffer can be destroyed before the page is
  // published. Holds no QPDF object or handle and no source buffer; its only
  // resource-typed data is page_image::tint_colorspace, a decoded colour space.
  class page_storage
  {
  public:

    int get_page_number() const { return page_number; }
    // the /Rotate the decoder applied to the cells, shapes and images
    int get_page_frame_angle() const { return page_frame_angle; }

    page_item<PAGE_DIMENSION>& get_page_dimension() { return page_dimension; }
    page_item<PAGE_SHAPES>& get_page_shapes() { return page_shapes; }
    page_item<PAGE_IMAGES>& get_page_images() { return page_images; }
    page_item<PAGE_WIDGETS>& get_page_widgets() { return page_widgets; }
    page_item<PAGE_HYPERLINKS>& get_page_hyperlinks() { return page_hyperlinks; }
    // every dictionary of the page's /Annots, by position (L195 (4), L199); widgets and links are subsets
    std::vector<annotation_row>& get_page_annotations() { return page_annotations; }

    // page_cells, the base stream the queries read, is also the public char
    // output unless decode_config::keep_char_cells suppressed it.
    page_item<PAGE_CELLS>& get_char_cells() { return char_cells_kept ? page_cells : no_char_cells; }
    page_item<PAGE_CELLS>& get_word_cells() { return word_cells; }
    page_item<PAGE_CELLS>& get_line_cells() { return line_cells; }

    bool has_word_cells() const { return word_cells_created; }
    bool has_line_cells() const { return line_cells_created; }

    using marked_content_record = std::tuple<std::size_t, std::string,
      std::array<double, 8>, int, std::string, std::string>;
    std::vector<marked_content_record> get_marked_content()
    {
      std::vector<marked_content_record> result;
      if(not has_marked_content) { return result; }
      for(std::size_t i=0; i<page_cells.size(); ++i)
        {
          const auto& cell = page_cells.at(i);
          if(cell.mcid<0 and cell.get_artifact_type().empty()) { continue; }
          result.emplace_back(i, cell.text, std::array<double, 8>{
            cell.r_x0, cell.r_y0, cell.r_x1, cell.r_y1,
            cell.r_x2, cell.r_y2, cell.r_x3, cell.r_y3},
            cell.mcid, cell.get_artifact_type(), cell.get_artifact_subtype());
        }
      return result;
    }

    bool intersects_with(std::array<double, 4> bbox,
                         bool chars = false,
                         bool shapes = true,
                         bool bitmaps = true);

    // Computed on the first call with the given arguments and kept with the
    // page, which does not change any more. Safe to call from several threads.
    const std::vector<std::array<double, 4>>& get_shape_lines(bool horizontal = true,
                                                              bool vertical = true,
                                                              double tolerance = 1e-3);
    const std::vector<std::array<double, 4>>&
    get_connected_shape_bounding_boxes(double tolerance = 0.0);

    pdf_timings& get_timings() { return timings; }
    const pdf_timings& get_timings() const { return timings; }

    pdf_render_instructions& get_instructions() { return instructions; }

    // Map one point of PDF user space (also a raw render-instruction point)
    // into the page frame of the parsed cells, and back.
    std::pair<double, double> to_page_frame_point(double x, double y) const;
    std::pair<double, double> from_page_frame_point(double x, double y) const;

    // The page_boundary box's origin after /Rotate: what the page frame subtracts.
    std::pair<double, double> get_page_frame_origin() const { return page_frame_origin; }

  private:

    friend class pdf_decoder<PAGE>;

    // Map a bbox from the raw content-stream space of the render instructions
    // onto the frame of the sanitized page items (see page_frame_* below).
    std::array<double, 4> to_page_frame(std::array<double, 4> bbox) const;

    // The queries skip the subpaths that the shapes table drops: the ones
    // entirely outside the page boundary.
    bool is_off_page(const shape_subpath& subpath) const;
    bool shape_visible_bbox(const shape_instruction& instr,
                            std::array<double, 4>& bbox) const;

    // The box of every visible shape, in the page frame.
    const std::vector<std::array<double, 4>>& get_visible_shape_boxes();
    std::vector<std::array<double, 4>> find_shape_lines(bool horizontal,
                                                        bool vertical,
                                                        double tol) const;

    int page_number = 0;

    page_item<PAGE_DIMENSION> page_dimension;

    page_item<PAGE_CELLS> page_cells;
    page_item<PAGE_CELLS> no_char_cells;
    bool char_cells_kept = false;
    bool has_marked_content = false;

    page_item<PAGE_SHAPES> page_shapes;
    page_item<PAGE_IMAGES> page_images;

    page_item<PAGE_WIDGETS>    page_widgets;
    page_item<PAGE_HYPERLINKS> page_hyperlinks;
    std::vector<annotation_row> page_annotations;

    page_item<PAGE_CELLS> word_cells;
    page_item<PAGE_CELLS> line_cells;
    bool word_cells_created = false;
    bool line_cells_created = false;

    pdf_render_instructions instructions;

    // The render instructions stay in unrotated user space (the renderer
    // orients its own canvas), while page_cells, page_shapes and page_images
    // are rotated and moved to the page boundary during decode. Geometry
    // queries that walk the instructions apply the same /Rotate and boundary
    // origin, so their boxes land in the frame of the cells.
    int page_frame_angle = 0;
    std::pair<double, double> page_frame_delta = {0.0, 0.0};
    std::pair<double, double> page_frame_origin = {0.0, 0.0};
    // the page boundary after /Rotate; page_frame_origin is its corner
    std::array<double, 4> page_frame_boundary = {0.0, 0.0, 0.0, 0.0};

    // The results of the shape queries. References into a std::map stay valid
    // when other entries are added.
    std::once_flag visible_shape_boxes_once;
    std::vector<std::array<double, 4>> visible_shape_boxes;
    std::mutex shape_queries_mutex;
    std::map<std::tuple<bool, bool, double>, std::vector<std::array<double, 4>>> shape_lines;
    std::map<double, std::vector<std::array<double, 4>>> connected_shape_boxes;

    pdf_timings timings;
  };

  namespace
  {
    inline bool bbox_intersects(std::array<double, 4> a,
                                std::array<double, 4> b)
    {
      if(a[0] > a[2]) { std::swap(a[0], a[2]); }
      if(a[1] > a[3]) { std::swap(a[1], a[3]); }
      if(b[0] > b[2]) { std::swap(b[0], b[2]); }
      if(b[1] > b[3]) { std::swap(b[1], b[3]); }

      return a[0] < b[2] and a[2] > b[0] and
             a[1] < b[3] and a[3] > b[1];
    }

    inline std::array<double, 4> clipped_bbox(std::array<double, 4> bbox,
                                              const clip_state_instruction& clip_state,
                                              bool& visible)
    {
      visible = true;
      if(not clip_state.has_clip()) { return bbox; }

      std::array<double, 4> result = bbox;
      bool applied_clip = false;
      for(const auto& path : clip_state.get_paths())
        {
          if(path.empty()) { continue; }

          const auto& xs = path.get_x();
          const auto& ys = path.get_y();
          std::array<double, 4> clip_bbox = {
            *std::min_element(xs.begin(), xs.end()),
            *std::min_element(ys.begin(), ys.end()),
            *std::max_element(xs.begin(), xs.end()),
            *std::max_element(ys.begin(), ys.end())
          };

          if(not bbox_intersects(result, clip_bbox))
            {
              visible = false;
              return bbox;
            }
          result = {
            std::max(result[0], clip_bbox[0]),
            std::max(result[1], clip_bbox[1]),
            std::min(result[2], clip_bbox[2]),
            std::min(result[3], clip_bbox[3])
          };
          applied_clip = true;
        }

      if(not applied_clip)
        {
          visible = false;
          return bbox;
        }

      return result;
    }

    inline bool shape_instruction_visible(const shape_instruction& instr)
    {
      const auto mode = instr.get_paint_mode();
      const bool paints_fill =
        mode == SHAPE_PAINT_FILL or mode == SHAPE_PAINT_FILL_STROKE;
      const bool paints_stroke =
        mode == SHAPE_PAINT_STROKE or mode == SHAPE_PAINT_FILL_STROKE;
      return (paints_fill and instr.get_fill_alpha() > 0.0) or
             (paints_stroke and instr.get_stroke_alpha() > 0.0);
    }

    inline bool shape_instruction_strokes_visible(const shape_instruction& instr)
    {
      const auto mode = instr.get_paint_mode();
      const bool paints_stroke =
        mode == SHAPE_PAINT_STROKE or mode == SHAPE_PAINT_FILL_STROKE;
      return paints_stroke and instr.get_stroke_alpha() > 0.0;
    }

    inline bool bbox_overlaps_with_tolerance(const std::array<double, 4>& a,
                                             const std::array<double, 4>& b,
                                             double tolerance)
    {
      return a[0] <= b[2] + tolerance and a[2] + tolerance >= b[0] and
             a[1] <= b[3] + tolerance and a[3] + tolerance >= b[1];
    }

    inline bool clip_axis_aligned_segment(double x0,
                                          double y0,
                                          double x1,
                                          double y1,
                                          const clip_state_instruction& clip_state,
                                          double tolerance,
                                          std::array<double, 4>& bbox)
    {
      bbox = {
        std::min(x0, x1),
        std::min(y0, y1),
        std::max(x0, x1),
        std::max(y0, y1)
      };

      if(not clip_state.has_clip()) { return true; }

      bool applied_clip = false;
      for(const auto& path : clip_state.get_paths())
        {
          if(path.empty()) { continue; }

          const auto& xs = path.get_x();
          const auto& ys = path.get_y();
          std::array<double, 4> clip_bbox = {
            *std::min_element(xs.begin(), xs.end()),
            *std::min_element(ys.begin(), ys.end()),
            *std::max_element(xs.begin(), xs.end()),
            *std::max_element(ys.begin(), ys.end())
          };

          const bool is_horizontal = std::abs(y1 - y0) <= tolerance;
          const bool is_vertical = std::abs(x1 - x0) <= tolerance;

          if(is_horizontal)
            {
              if(y0 < clip_bbox[1] - tolerance or y0 > clip_bbox[3] + tolerance)
                {
                  return false;
                }

              bbox[0] = std::max(bbox[0], clip_bbox[0]);
              bbox[2] = std::min(bbox[2], clip_bbox[2]);
              if(bbox[0] > bbox[2] + tolerance) { return false; }
              applied_clip = true;
            }
          else if(is_vertical)
            {
              if(x0 < clip_bbox[0] - tolerance or x0 > clip_bbox[2] + tolerance)
                {
                  return false;
                }

              bbox[1] = std::max(bbox[1], clip_bbox[1]);
              bbox[3] = std::min(bbox[3], clip_bbox[3]);
              if(bbox[1] > bbox[3] + tolerance) { return false; }
              applied_clip = true;
            }
          else
            {
              return false;
            }
        }

      return applied_clip;
    }

    // Merges boxes into the bounds of the groups that touch within a tolerance.
    // A group starts at the first box that is left and takes every box that
    // touches its bounds, until none does. The boxes sit in a binary tree with
    // the bounds of every node, so only the neighbourhood of a group is visited.
    class bbox_merger
    {
    public:

      bbox_merger(const std::vector<std::array<double, 4>>& boxes_, double tol_):
        boxes(boxes_),
        tol(tol_),
        merged(boxes_.size(), false)
      {
        for(size_t i = 0; i < boxes.size(); ++i)
          {
            // a box with a NaN touches nothing, and cannot be sorted
            const auto& b = boxes[i];
            if(b[0] <= b[2] and b[1] <= b[3]) { order.push_back(i); }
          }

        if(not order.empty())
          {
            nodes.reserve(2 * (order.size() / leaf_size + 1));
            build(0, order.size());
          }
      }

      std::vector<std::array<double, 4>> merge()
      {
        std::vector<std::array<double, 4>> result;
        for(size_t i = 0; i < boxes.size(); ++i)
          {
            if(merged[i]) { continue; }

            // the tree hands box i back on the first pass, which changes nothing
            std::array<double, 4> group = boxes[i];
            while(not nodes.empty() and absorb(0, group)) {}
            result.push_back(group);
          }
        return result;
      }

    private:

      static constexpr size_t leaf_size = 8;

      struct node
      {
        std::array<double, 4> bbox;
        size_t begin, end; // range of `order`
        size_t left, right; // children, 0 for a leaf
        size_t remaining;   // boxes that no group has taken yet
      };

      static void extend(std::array<double, 4>& a, const std::array<double, 4>& b)
      {
        a = {std::min(a[0], b[0]), std::min(a[1], b[1]),
             std::max(a[2], b[2]), std::max(a[3], b[3])};
      }

      size_t build(size_t begin, size_t end)
      {
        const size_t index = nodes.size();
        std::array<double, 4> bbox = boxes[order[begin]];
        for(size_t k = begin + 1; k < end; ++k) { extend(bbox, boxes[order[k]]); }
        nodes.push_back({bbox, begin, end, 0, 0, end - begin});

        if(end - begin > leaf_size)
          {
            // halve the wider side
            const size_t axis = (bbox[2] - bbox[0] >= bbox[3] - bbox[1]) ? 0 : 1;
            const size_t middle = begin + (end - begin) / 2;
            std::nth_element(order.begin() + begin, order.begin() + middle, order.begin() + end,
                             [&](size_t a, size_t b) { return boxes[a][axis] < boxes[b][axis]; });

            const size_t left = build(begin, middle);
            const size_t right = build(middle, end);
            nodes[index].left = left;
            nodes[index].right = right;
          }

        return index;
      }

      // Moves the boxes that touch `group` into it. False when there are none.
      bool absorb(size_t index, std::array<double, 4>& group)
      {
        node& n = nodes[index];
        if(n.remaining == 0 or not bbox_overlaps_with_tolerance(group, n.bbox, tol)) { return false; }

        const size_t before = n.remaining;
        if(n.left != 0)
          {
            absorb(n.left, group);
            absorb(n.right, group);
            n.remaining = nodes[n.left].remaining + nodes[n.right].remaining;
          }
        else
          {
            for(size_t k = n.begin; k < n.end; ++k)
              {
                const size_t i = order[k];
                if(merged[i] or not bbox_overlaps_with_tolerance(group, boxes[i], tol)) { continue; }

                extend(group, boxes[i]);
                merged[i] = true;
                n.remaining -= 1;
              }
          }
        return n.remaining != before;
      }

      const std::vector<std::array<double, 4>>& boxes;
      const double tol;

      std::vector<size_t> order;
      std::vector<node> nodes;
      std::vector<bool> merged;
    };
  }

  bool page_storage::intersects_with(std::array<double, 4> bbox,
                                          bool chars,
                                          bool shapes,
                                          bool bitmaps)
  {
    if(bbox[0] > bbox[2]) { std::swap(bbox[0], bbox[2]); }
    if(bbox[1] > bbox[3]) { std::swap(bbox[1], bbox[3]); }

    if(chars)
      {
        for(auto& cell : page_cells)
          {
            if(not cell.active or cell.text.empty()) { continue; }
            // only text that leaves ink on the page
            if(cell.visibility != TEXT_VISIBILITY_PAINTED) { continue; }

            std::array<double, 4> cell_bbox = {
              std::min({cell.r_x0, cell.r_x1, cell.r_x2, cell.r_x3}),
              std::min({cell.r_y0, cell.r_y1, cell.r_y2, cell.r_y3}),
              std::max({cell.r_x0, cell.r_x1, cell.r_x2, cell.r_x3}),
              std::max({cell.r_y0, cell.r_y1, cell.r_y2, cell.r_y3})
            };
            if(bbox_intersects(bbox, cell_bbox)) { return true; }
          }
      }

    if(shapes)
      {
        for(const auto& shape_bbox : get_visible_shape_boxes())
          {
            if(bbox_intersects(bbox, shape_bbox)) { return true; }
          }
      }

    if(bitmaps)
      {
        for(auto& image : page_images)
          {
            if(not image.is_visible) { continue; }

            std::array<double, 4> image_bbox = image.has_visible_bbox
              ? std::array<double, 4>{image.visible_x0, image.visible_y0,
                                      image.visible_x1, image.visible_y1}
              : std::array<double, 4>{image.x0, image.y0, image.x1, image.y1};
            if(bbox_intersects(bbox, image_bbox)) { return true; }
          }
      }

    return false;
  }

  bool page_storage::is_off_page(const shape_subpath& subpath) const
  {
    // the polyline of the shapes table, curves sampled the same way
    std::vector<double> x = {subpath.get_x0()};
    std::vector<double> y = {subpath.get_y0()};

    const auto& xs = subpath.get_px();
    const auto& ys = subpath.get_py();
    size_t i = 0;
    for(const auto op : subpath.get_ops())
      {
        const size_t n = op == SEGMENT_CUBIC_TO ? 3 : 1;
        if(i + n > std::min(xs.size(), ys.size())) { break; }

        if(op == SEGMENT_CUBIC_TO)
          {
            utils::values::sample_cubic(x.back(), y.back(),
                                        xs[i], ys[i], xs[i+1], ys[i+1], xs[i+2], ys[i+2],
                                        8, [&](double x_, double y_) { x.push_back(x_); y.push_back(y_); });
          }
        else
          {
            x.push_back(xs[i]);
            y.push_back(ys[i]);
          }
        i += n;
      }

    if(page_frame_angle != 0)
      {
        for(size_t l = 0; l < x.size(); ++l)
          {
            utils::values::rotate_inplace(page_frame_angle, x[l], y[l]);
            utils::values::translate_inplace(page_frame_delta, x[l], y[l]);
          }
      }

    return utils::values::polyline_outside(x, y, page_frame_boundary);
  }

  bool page_storage::shape_visible_bbox(const shape_instruction& instr,
                                        std::array<double, 4>& bbox) const
  {
    if(not shape_instruction_visible(instr)) { return false; }

    bool have_point = false;
    auto include_point = [&](double x, double y) {
      if(not have_point)
        {
          bbox = {x, y, x, y};
          have_point = true;
          return;
        }
      bbox[0] = std::min(bbox[0], x);
      bbox[1] = std::min(bbox[1], y);
      bbox[2] = std::max(bbox[2], x);
      bbox[3] = std::max(bbox[3], y);
    };

    for(const auto& subpath : instr.get_subpaths())
      {
        if(is_off_page(subpath)) { continue; }

        include_point(subpath.get_x0(), subpath.get_y0());
        const auto& xs = subpath.get_px();
        const auto& ys = subpath.get_py();
        for(size_t i = 0; i < std::min(xs.size(), ys.size()); ++i)
          {
            include_point(xs[i], ys[i]);
          }
      }

    if(not have_point) { return false; }

    const double stroke_pad = shape_instruction_strokes_visible(instr)
      ? std::max(0.0, instr.get_line_width()) * 0.5
      : 0.0;
    bbox[0] -= stroke_pad;
    bbox[1] -= stroke_pad;
    bbox[2] += stroke_pad;
    bbox[3] += stroke_pad;

    bool visible = true;
    bbox = clipped_bbox(bbox, instr.get_clip_state(), visible);
    return visible;
  }

  const std::vector<std::array<double, 4>>& page_storage::get_visible_shape_boxes()
  {
    std::call_once(visible_shape_boxes_once, [this] {
      for(const auto& instr : instructions.get_shape_instructions())
        {
          std::array<double, 4> bbox = {0.0, 0.0, 0.0, 0.0};
          if(shape_visible_bbox(instr, bbox)) { visible_shape_boxes.push_back(to_page_frame(bbox)); }
        }
    });

    return visible_shape_boxes;
  }

  const std::vector<std::array<double, 4>>&
  page_storage::get_shape_lines(bool horizontal,
                                bool vertical,
                                double tolerance)
  {
    const double tol = std::max(0.0, tolerance);

    const std::lock_guard<std::mutex> guard(shape_queries_mutex);
    const auto key = std::make_tuple(horizontal, vertical, tol);
    auto itr = shape_lines.find(key);
    if(itr == shape_lines.end())
      {
        itr = shape_lines.emplace(key, find_shape_lines(horizontal, vertical, tol)).first;
      }
    return itr->second;
  }

  std::vector<std::array<double, 4>>
  page_storage::find_shape_lines(bool horizontal,
                                 bool vertical,
                                 double tol) const
  {
    std::vector<std::array<double, 4>> result;
    if(not horizontal and not vertical) { return result; }

    // a quarter-turn /Rotate swaps the axes between the raw instruction
    // space and the page frame the caller asks about
    const bool swaps_axes = (std::abs(page_frame_angle) % 180) == 90;

    for(const auto& instr : instructions.get_shape_instructions())
      {
        if(not shape_instruction_strokes_visible(instr)) { continue; }

        for(const auto& subpath : instr.get_subpaths())
          {
            if(is_off_page(subpath)) { continue; }

            double curr_x = subpath.get_x0();
            double curr_y = subpath.get_y0();
            double last_x = curr_x;
            double last_y = curr_y;

            const auto& ops = subpath.get_ops();
            const auto& xs = subpath.get_px();
            const auto& ys = subpath.get_py();
            size_t point_index = 0;

            auto maybe_add_line = [&](double x0, double y0,
                                      double x1, double y1) {
              const bool is_horizontal = std::abs(y1 - y0) <= tol;
              const bool is_vertical = std::abs(x1 - x0) <= tol;

              if(is_horizontal and is_vertical) { return; }
              if(not is_horizontal and not is_vertical) { return; }

              const bool frame_horizontal = swaps_axes ? is_vertical : is_horizontal;
              const bool frame_vertical = swaps_axes ? is_horizontal : is_vertical;
              if((frame_horizontal and not horizontal) or
                 (frame_vertical and not vertical))
                {
                  return;
                }

              std::array<double, 4> bbox = {0.0, 0.0, 0.0, 0.0};
              if(clip_axis_aligned_segment(x0, y0, x1, y1,
                                           instr.get_clip_state(), tol, bbox))
                {
                  result.push_back(to_page_frame(bbox));
                }
            };

            for(const auto op : ops)
              {
                if(op == SEGMENT_LINE_TO)
                  {
                    if(point_index >= std::min(xs.size(), ys.size())) { break; }

                    const double next_x = xs[point_index];
                    const double next_y = ys[point_index];
                    maybe_add_line(curr_x, curr_y, next_x, next_y);

                    curr_x = next_x;
                    curr_y = next_y;
                    last_x = curr_x;
                    last_y = curr_y;
                    point_index += 1;
                  }
                else if(op == SEGMENT_CUBIC_TO)
                  {
                    if(point_index + 2 >= std::min(xs.size(), ys.size())) { break; }

                    curr_x = xs[point_index + 2];
                    curr_y = ys[point_index + 2];
                    last_x = curr_x;
                    last_y = curr_y;
                    point_index += 3;
                  }
              }

            if(subpath.get_closing_type() == CLOSED)
              {
                maybe_add_line(last_x, last_y, subpath.get_x0(), subpath.get_y0());
              }
          }
      }

    return result;
  }

  const std::vector<std::array<double, 4>>&
  page_storage::get_connected_shape_bounding_boxes(double tolerance)
  {
    const double tol = std::max(0.0, tolerance);

    const std::lock_guard<std::mutex> guard(shape_queries_mutex);
    auto itr = connected_shape_boxes.find(tol);
    if(itr == connected_shape_boxes.end())
      {
        itr = connected_shape_boxes.emplace(tol, bbox_merger(get_visible_shape_boxes(), tol).merge()).first;
      }
    return itr->second;
  }

  std::array<double, 4> page_storage::to_page_frame(std::array<double, 4> bbox) const
  {
    // the rotation page_shapes received in rotate_contents() ...
    utils::values::transform_bottomleft_bbox_inplace(page_frame_angle,
                                                     page_frame_delta, bbox);

    // ... followed by the translation the dimension sanitator applied
    bbox[0] -= page_frame_origin.first;
    bbox[1] -= page_frame_origin.second;
    bbox[2] -= page_frame_origin.first;
    bbox[3] -= page_frame_origin.second;

    return bbox;
  }

  std::pair<double, double>
  page_storage::to_page_frame_point(double x, double y) const
  {
    utils::values::rotate_inplace(page_frame_angle, x, y);
    utils::values::translate_inplace(page_frame_delta, x, y);
    return {x - page_frame_origin.first, y - page_frame_origin.second};
  }

  std::pair<double, double>
  page_storage::from_page_frame_point(double x, double y) const
  {
    x += page_frame_origin.first - page_frame_delta.first;
    y += page_frame_origin.second - page_frame_delta.second;
    utils::values::rotate_inplace(-page_frame_angle, x, y);
    return {x, y};
  }

}

#endif
