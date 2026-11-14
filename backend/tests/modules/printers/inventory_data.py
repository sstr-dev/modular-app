"""Sample Spoolman and FilaMan payloads."""

FILAMENTS = [
    {"id": 1, "name": "Galaxy Black", "material": "PLA", "color_hex": "1a1a1a"},
    {"id": 2, "name": "Signal Red", "material": "PETG", "color_hex": "FF0000"},
    {"id": 3, "name": "No material"},
]
SPOOLS = {
    7: {
        "id": 7,
        "filament": {
            "name": "Galaxy Black",
            "material": "PLA",
            "color_hex": "1a1a1a",
            "vendor": {"name": "Prusament"},
            "weight": 1000,
            "diameter": 1.75,
            "density": 1.24,
        },
        "remaining_weight": 640.5,
        "location": "Shelf A",
    },
    8: {"id": 8, "filament": {"name": "Signal Red", "material": "PETG"}},
}
FILAMAN_FILAMENT = {
    "id": 3,
    "designation": "Prusament PLA",
    "material_type": "PLA",
    "diameter_mm": 1.75,
    "density_g_cm3": 1.24,
    "raw_material_weight_g": 1000,
    "manufacturer": {"id": 1, "name": "Prusa"},
    "colors": [
        {
            "id": 1,
            "position": 0,
            "display_name_override": None,
            "color": {"id": 4, "name": "Galaxy Black", "hex_code": "#1A1A1A"},
        }
    ],
}
FILAMAN_SPOOL = {
    "id": 21,
    "filament_id": 3,
    "location_id": 2,
    "remaining_weight_g": 800,
    "metrics": {"effective_remaining_weight_g": 790.5},
    "filament": FILAMAN_FILAMENT,
}
