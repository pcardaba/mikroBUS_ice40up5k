"""Write the KiCad project file (mikroBUS_ice40up5k.kicad_pro) and the library tables.

Design rules follow JLCPCB 4-layer standard capabilities with margin:
  track/space >= 0.127 mm (JLC 0.09), via 0.3 mm drill / 0.6 mm pad, hole-to-hole 0.25 mm,
  copper-to-edge 0.3 mm, silkscreen text >= 0.8 mm high, 0.15 mm stroke.
"""
import json
import os
import kisch

ROOT = kisch.ROOT


def netclass(name, track, clearance, via_d=0.6, via_drill=0.3, prio=0):
    return {"bus_width": 12, "clearance": clearance, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
            "diff_pair_width": 0.2, "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1,
            "name": name, "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": prio,
            "schematic_color": "rgba(0, 0, 0, 0.000)", "track_width": track, "via_diameter": via_d,
            "via_drill": via_drill, "wire_width": 6}


def project():
    return {
        "board": {
            "3dviewports": [],
            "design_settings": {
                "defaults": {
                    "board_outline_line_width": 0.05, "copper_line_width": 0.2, "copper_text_size_h": 1.0,
                    "copper_text_size_v": 1.0, "copper_text_thickness": 0.15, "other_line_width": 0.1,
                    "silk_line_width": 0.15, "silk_text_size_h": 0.8, "silk_text_size_v": 0.8,
                    "silk_text_thickness": 0.15,
                },
                "rules": {
                    "max_error": 0.005, "min_clearance": 0.127, "min_connection": 0.0,
                    "min_copper_edge_clearance": 0.3, "min_groove_width": 0.0, "min_hole_clearance": 0.2,
                    "min_hole_to_hole": 0.25, "min_microvia_diameter": 0.2, "min_microvia_drill": 0.1,
                    "min_resolved_spokes": 2, "min_silk_clearance": 0.0, "min_text_height": 0.8,
                    "min_text_thickness": 0.15, "min_through_hole_diameter": 0.3, "min_track_width": 0.127,
                    "min_via_annular_width": 0.13, "min_via_diameter": 0.5, "solder_mask_to_copper_clearance": 0.0,
                    "use_height_for_length_calcs": True,
                },
                "track_widths": [0.0, 0.15, 0.2, 0.3, 0.5],
                "via_dimensions": [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.6, "drill": 0.3}],
                "diff_pair_dimensions": [],
                "rule_severities": {"lib_footprint_issues": "ignore", "lib_footprint_mismatch": "ignore"},
                "zones_allow_external_fillets": False,
            },
            "layer_presets": [], "viewports": [],
        },
        "boards": [],
        "erc": {"erc_exclusions": [], "meta": {"version": 0}, "pin_map": [], "rule_severities": {}},
        "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
        "meta": {"filename": "mikroBUS_ice40up5k.kicad_pro", "version": 3},
        "net_settings": {
            "classes": [
                netclass("Default", 0.15, 0.127, prio=2147483647),
                netclass("Power", 0.3, 0.15, prio=0),
                netclass("Clock", 0.15, 0.2, prio=1),
            ],
            "meta": {"version": 4},
            "net_colors": None,
            "netclass_assignments": None,
            "netclass_patterns": [
                {"netclass": "Power", "pattern": "+3V3"}, {"netclass": "Power", "pattern": "+3V3F"}, {"netclass": "Power", "pattern": "+1V2"},
                {"netclass": "Power", "pattern": "*VCCPLL"},
                {"netclass": "Power", "pattern": "GND"},
                {"netclass": "Power", "pattern": "*+3V3_MB"}, {"netclass": "Power", "pattern": "*+3V3_USB"},
                {"netclass": "Power", "pattern": "*VBUS"},
                {"netclass": "Clock", "pattern": "*CLK_48M"}, {"netclass": "Clock", "pattern": "Net-(X1-OUT)"}, {"netclass": "Clock", "pattern": "*MB_SCK"},
                {"netclass": "Clock", "pattern": "*FLASH_SCK"},
            ],
        },
        "pcbnew": {"page_layout_descr_file": ""},
        "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
        "sheets": [[kisch.SHEET_UUID, "Root"]],
        "text_variables": {},
    }


# Decoupling capacitors placed inside the courtyard of the IC they decouple (bodies and pads keep their clearance;
# only the courtyard rectangles overlap): (IC, capacitors).  Any other courtyard overlap stays a DRC error.
COURTYARD_PAIRS = [("U2", ["C2", "C3"]), ("U3", ["C2"]), ("X1", ["C15"]), ("U4", ["R7"]),
                   ("U7", ["C22"]), ("D6", ["R28"]), ("D7", ["R28"])]


def dru():
    """Custom DRC rules (mikroBUS_ice40up5k.kicad_dru)."""
    out = ["(version 1)"]
    for ic, caps in COURTYARD_PAIRS:
        cs = " || ".join("%s.Reference == '%s'" % ("{}", c) for c in caps)
        cond = "(A.Reference == '%s' && (%s)) || (B.Reference == '%s' && (%s))" % (
            ic, cs.format(*["B"] * len(caps)), ic, cs.format(*["A"] * len(caps)))
        out.append('(rule "decoupling next to %s: courtyards may overlap"\n'
                   '  (constraint courtyard_clearance (min -3mm))\n  (condition "%s"))' % (ic, cond))
    return "\n".join(out) + "\n"


def main():
    with open(os.path.join(ROOT, "mikroBUS_ice40up5k.kicad_dru"), "w") as f:
        f.write(dru())
    with open(os.path.join(ROOT, "mikroBUS_ice40up5k.kicad_pro"), "w") as f:
        json.dump(project(), f, indent=2)
        f.write("\n")
    with open(os.path.join(ROOT, "sym-lib-table"), "w") as f:
        f.write('(sym_lib_table\n  (version 7)\n  (lib (name "mikroBUS_ice40up5k")(type "KiCad")'
                '(uri "${KIPRJMOD}/lib/mikroBUS_ice40up5k.kicad_sym")(options "")'
                '(descr "Project symbols: iCE40UP5K, LDO, load switch, SPI flash, RGB LED, +3V3F"))\n)\n')
    with open(os.path.join(ROOT, "fp-lib-table"), "w") as f:
        f.write('(fp_lib_table\n  (version 7)\n  (lib (name "mikroBUS_ice40up5k")(type "KiCad")'
                '(uri "${KIPRJMOD}/lib/mikroBUS_ice40up5k.pretty")(options "")(descr "Project footprints: Nationstar RGB LED"))\n)\n')
    print("written mikroBUS_ice40up5k.kicad_pro, .kicad_dru, sym-lib-table, fp-lib-table")


if __name__ == "__main__":
    main()
