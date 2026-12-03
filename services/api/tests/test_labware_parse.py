"""The text fallback for labware dimensions: no network, plain strings in, millimetres out."""

import pytest

from kone_api.labware_parse import parse_dimensions

WELLPLATE = (
    "The length of the 96-well standard microplate is 127.71 mm x the width 85.43 mm and the height is 14.10 mm (shown in fig.1 "
    "and fig. 2 below). The 96-well standard format microplate has 12 columns (1-12) and 8 rows (A-H) for easy identification "
    "of the cells.\n\n| 96-Well Standard Plate Dimensions | |\n|---|---|\n| L | 127.71 mm |\n| W | 85.43 mm |\n| H | 14.10 mm |\n"
    "| X1 | 14.36 mm |\n| Xn | 113.36 mm |\n| Y1 | 11.22 mm |\n| Yn | 74.22 mm |\n| P | 9.00 mm |\n| D | 6.94 mm |\n"
    "| Hw (U-Bottom) | 10.85 mm |\n| Hw (F-Bottom) | 10.65 mm |\n| Columns (1-12) | 12 |\n| Rows (A-H) | 8 |")


def test_a_real_microplate_page():
    assert parse_dimensions(WELLPLATE) == {"length_mm": 127.71, "width_mm": 85.43, "height_mm": 14.1, "pitch_mm": 9.0,
                                           "well_diameter_mm": 6.94, "rows": 8, "columns": 12}


@pytest.mark.parametrize("text, size", [
    ("127.76 x 85.48 x 14.35 mm", (127.76, 85.48, 14.35)),
    ("Footprint 127,76 × 85,48 × 14,35 mm", (127.76, 85.48, 14.35)),
    ("128 mm x 86 mm x 15 mm", (128, 86, 15)),
    ("L x W x H: 205 x 96 x 60 mm", (205, 96, 60)),
    ("Dimensions (L×W×H) 12.8 x 8.5 x 1.4 cm", (128, 85, 14)),
    ("Size: 5 x 3.5 x 2 in", (127, 88.9, 50.8)),
])
def test_bare_triples_are_length_width_height(text, size):
    out = parse_dimensions(text)
    assert (out["length_mm"], out["width_mm"], out["height_mm"]) == pytest.approx(size)


def test_labelled_values_and_table_rows():
    assert parse_dimensions("Length: 127.8 mm, Width 85.5mm, Height (mm): 14.4") == {"length_mm": 127.8, "width_mm": 85.5, "height_mm": 14.4}
    assert parse_dimensions("| Length | 20.5 cm |\n| Width | 9.6 cm |\n| Height | 6 cm |") == {"length_mm": 205, "width_mm": 96, "height_mm": 60}
    assert parse_dimensions("Width 85.5 mm, 300 x 200 x 100 mm carton") == {"width_mm": 85.5, "length_mm": 300, "height_mm": 100}  # labels win


def test_round_items():
    assert parse_dimensions("Petri dish Ø 90 x 15 mm") == {"diameter_mm": 90, "height_mm": 15}
    assert parse_dimensions("90 mm diameter x 15 mm height") == {"diameter_mm": 90, "height_mm": 15}
    assert parse_dimensions("Outer diameter: 17 mm. Length 120 mm. 15 mL conical tube") == {"diameter_mm": 17, "length_mm": 120, "volume_ml": 15}
    assert parse_dimensions("O.D. 70 mm, height 95 mm, capacity 250 ml") == {"diameter_mm": 70, "height_mm": 95, "volume_ml": 250}


def test_grids():
    assert parse_dimensions("6 columns x 4 rows") == {"rows": 4, "columns": 6}
    assert parse_dimensions("3 rows of 6 tubes") == {"rows": 3, "columns": 6}
    assert parse_dimensions("8 x 12 wells, well spacing 9 mm, well depth 10.9 mm") == {"rows": 8, "columns": 12, "pitch_mm": 9, "well_depth_mm": 10.9}
    assert parse_dimensions("384-well plate, pitch: 4.5 mm") == {"rows": 16, "columns": 24, "pitch_mm": 4.5}
    assert parse_dimensions("24 positions, centre-to-centre 20 mm") == {"rows": 4, "columns": 6, "pitch_mm": 20}
    assert parse_dimensions("Working volume 360 µL") == {"volume_ml": 0.36}


def test_nothing_found_and_out_of_range():
    assert parse_dimensions("") == {} and parse_dimensions("| | |\n???") == {} and parse_dimensions("Length of 96 samples") == {}
    assert parse_dimensions("Length: 3000 mm, width 0 mm") == {}
