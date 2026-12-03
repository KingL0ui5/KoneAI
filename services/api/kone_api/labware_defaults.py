"""Standard labware dimensions used when a web lookup finds none. Each entry names the page the numbers were read from."""

from __future__ import annotations

DEFAULTS: dict[str, dict] = {
    "plate_96": {
        "name": "96-well plate",
        "kind": "well_plate",
        "size_mm": [127.76, 85.48, 14.35],
        "grid": {"rows": 8, "cols": 12, "pitch_mm": 9.0, "hole_diameter_mm": 6.96, "depth_mm": None},
        "source_url": "https://en.wikipedia.org/wiki/Microplate",
        "source_title": "Microplate - Wikipedia (ANSI/SLAS footprint, height and well positions)",
    },
    "rack_50ml": {
        "name": "50 mL tube rack",
        "kind": "tube_rack",
        "size_mm": [127.6, 85.6, 80.0],
        "grid": {"rows": 2, "cols": 3, "pitch_mm": 40.0, "hole_diameter_mm": 30.0, "depth_mm": None},
        "source_url": "https://ariumlab.com/product/3x2-50ml-tube-holder/",
        "source_title": "3x2 50mL Tube Holder - Ariumlab",
    },
    "rack_15ml": {
        "name": "15 mL tube rack",
        "kind": "tube_rack",
        "size_mm": [127.6, 85.6, 78.0],
        "grid": {"rows": 4, "cols": 6, "pitch_mm": 20.0, "hole_diameter_mm": None, "depth_mm": None},
        "source_url": "https://ariumlab.com/product/4x6-15ml-tube-holder/",
        "source_title": "4x6 15mL Tube Holder - Ariumlab",
    },
    "dish_stack": {
        "name": "Petri dish stack",
        "kind": "dish",
        "size_mm": [90.0, 90.0, 75.0],  # 5 dishes of 90 x 15 mm; lid nesting ignored
        "grid": None,
        "stack": 5,
        "source_url": "https://www.sibata.co.jp/en/item/064330-9015/",
        "source_title": "Petri Dish SH90-15 - SIBATA SCIENTIFIC TECHNOLOGY LTD",
    },
    "tip_box": {
        "name": "Pipette tip box",
        "kind": "tip_box",
        "size_mm": [122.0, 95.0, 68.0],
        # pitch_mm is the standard 9 mm multichannel spacing, not stated on the page
        "grid": {"rows": 8, "cols": 12, "pitch_mm": 9.0, "hole_diameter_mm": 5.0, "depth_mm": None},
        "source_url": "https://www.harfington.com/products/p-1014748",
        "source_title": "Pipette Tips Box 96-Well Polypropylene Tip Holder Container for 200ul Pipettor - Harfington",
    },
    "beaker": {
        "name": "Beaker",
        "kind": "beaker",
        "size_mm": [70.0, 70.0, 95.0],
        "grid": None,
        "volume_ml": 250.0,
        "source_url": "https://www.haeberle-lab.de/en/beakers-glass-duran-low-form/9013036",
        "source_title": "Beakers glass, DURAN, low form, 250 ml (211063604) - haeberle",
    },
    "reagent_bottle": {
        "name": "Reagent bottle",
        "kind": "bottle",
        "size_mm": [86.0, 86.0, 176.0],
        "grid": None,
        "volume_ml": 500.0,
        "source_url": "https://www.scientificlabs.com/en/product/glass-bottles/2180144",
        "source_title": "DURAN Original GL45 Laboratory Bottle Clear without Screw Cap and Pouring Ring 500mL - SLS",
    },
    "transport_box": {
        "name": "Transport box",
        "kind": "box",
        "size_mm": [133.0, 133.0, 51.0],
        # pitch_mm is our own typical figure; the page gives only the 9 x 9 array and 12.7 mm cell opening
        "grid": {"rows": 9, "cols": 9, "pitch_mm": 14.0, "hole_diameter_mm": 12.7, "depth_mm": None},
        "source_url": "https://www.scientificlabs.com/en/product/cryoboxes/ARG1680",
        "source_title": "Cardboard Freezer Box Standard 2 with 81-Place Divider, 133 x 133 x 50mm - SLS",
    },
    "tube_15ml": {
        "name": "15 mL tube",
        "kind": "tube",
        "size_mm": [17.0, 17.0, 120.0],
        "grid": None,
        "volume_ml": 15.0,
        "source_url": "https://ecatalog.corning.com/life-sciences/b2c/US/en/Liquid-Handling/Tubes,-Liquid-Handling/Centrifuge-Tubes/Falcon%C2%AE-Conical-Centrifuge-Tubes/p/352097",
        "source_title": "Falcon 15 mL High Clarity PP Centrifuge Tube, Conical Bottom (352097) - Corning",
    },
    "pipette": {
        "name": "Single-channel pipette",
        "kind": "pipette",
        # the page gives only the 242 mm length (1-channel, 1,000 uL); the 60 x 60 mm stand footprint is our own typical figure
        "size_mm": [60.0, 60.0, 242.0],
        "grid": None,
        "source_url": "https://www.eppendorf.com/product-media/doc/en/672922/Liquid-Handling_Technical-data_Research-plus_Eppendorf-Research-plus-Performance-Data-Sheet.pdf",
        "source_title": "Eppendorf Research plus Pipette Performance Data Sheet - Eppendorf",
    },
    "centrifuge_mini": {
        "name": "Benchtop microcentrifuge",
        "kind": "instrument",
        "size_mm": [230.0, 225.0, 130.0],
        "grid": None,
        "source_url": "https://www.carlroth.com/com/en/microlitre-centrifuges/small-centrifuges-minispin-basic/p/1k1y.1",
        "source_title": "Small centrifuges MiniSpin Basic (W x D x H 225 x 230 x 130 mm) - Carl ROTH",
    },
    "thermocycler": {
        "name": "Thermocycler (PCR machine)",
        "kind": "instrument",
        "size_mm": [470.0, 260.0, 230.0],
        "grid": None,
        "source_url": "https://www.bio-rad.com/en-us/product/t100-thermal-cycler?ID=LGTWGIE8Z",
        "source_title": "T100 Thermal Cycler (W x D x H 26 x 47 x 23 cm) - Bio-Rad",
    },
    "vortex": {
        "name": "Vortex mixer",
        "kind": "instrument",
        "size_mm": [165.0, 122.0, 165.0],
        "grid": None,
        "source_url": "https://labsup.net/products/vortex-genie-2",
        "source_title": "Vortex-Genie 2 (base D x W x H 165 x 122 x 165 mm) - Laboratory Supply Network",
    },
}

KIND_DEFAULT: dict[str, str] = {
    "well_plate": "plate_96",
    "tube_rack": "rack_15ml",
    "tube": "tube_15ml",
    "tip_box": "tip_box",
    "dish": "dish_stack",
    "beaker": "beaker",
    "bottle": "reagent_bottle",
    "box": "transport_box",
    "pipette": "pipette",
    "instrument": "centrifuge_mini",
}
