import io
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from PIL import Image  # noqa: E402

from core import chartpng as C  # noqa: E402


def img(data):
    return Image.open(io.BytesIO(data)).convert("RGBA")


def test_png_is_valid_and_sized():
    im = img(C.render([10, 50, 90, 20] * 15, 440, 120))
    assert im.size == (440, 120)


def test_high_values_draw_near_top_and_low_near_bottom():
    hi = img(C.render([100.0] * 30, 200, 100, color=(255, 0, 0)))
    lo = img(C.render([0.0] * 30, 200, 100, color=(255, 0, 0)))
    px = lambda im, x, y: im.getpixel((x, y))  # noqa: E731
    assert px(hi, 100, 3)[0] > 200 and px(hi, 100, 3)[3] > 200          # красная линия у верхнего края
    assert px(lo, 100, 97)[0] > 200 and px(lo, 100, 97)[3] > 200        # и у нижнего
    assert px(lo, 100, 40)[3] <= 40                                     # между ними пусто (только сетка)


def test_area_fill_under_line_and_gridlines_and_warn():
    im = img(C.render([60.0] * 40, 200, 100, color=(0, 200, 0), warn=80))
    line_y = round(97 - 94 * 0.6)
    assert im.getpixel((100, line_y))[3] > 200
    assert 10 < im.getpixel((100, 90))[3] < 120                         # заливка под линией
    assert im.getpixel((100, 5))[3] == 0 or im.getpixel((100, 5))[3] < 40   # над линией - почти прозрачно


def test_short_series_and_speed():
    assert img(C.render([], 100, 50)).size == (100, 50)
    assert img(C.render([5], 100, 50)).size == (100, 50)
    t = time.time()
    for _ in range(5):
        C.render([i % 100 for i in range(60)], 440, 120)
    assert (time.time() - t) / 5 < 0.35                                 # кадр рисуется заметно быстрее шага обновления (1.5 с)


def test_short_history_is_drawn_on_the_right_side():
    im = img(C.render([100.0, 100.0, 100.0], 200, 100, color=(255, 0, 0), span=60))
    assert im.getpixel((20, 3))[3] == 0 and im.getpixel((197, 3))[3] > 200      # слева пока пусто, справа - данные


def test_ring_draws_arc_and_track():
    from core.chartpng import Ring
    r = Ring(48, 6)
    full, empty, half = r.render(100, (10, 200, 30)), r.render(0, (10, 200, 30)), r.render(50, (10, 200, 30))
    for data in (full, empty, half):
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert len({len(full), len(empty), len(half)}) >= 2 or full != empty
    assert full != empty and half != full and half != empty
    import time
    t = time.time()
    for p in range(0, 100, 5):
        r.render(p, (1, 2, 3))
    assert time.time() - t < 2.0                      # кадры анимации должны быть дешёвыми
