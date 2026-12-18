"""Profiles: the user's characters, their jobs, merits, gear and gearsets (spec §5.5)."""

MIN_LEVEL, MAX_LEVEL = 1, 75

# Every new character starts with these at level 1.
BEGINNER_JOBS = ["WAR", "MNK", "WHM", "BLM", "RDM", "THF"]

# Gearset slots in the game's equipment-window order: (id, label, item slot).
GEAR_SLOTS = [
    ("main", "Main", "Main"), ("sub", "Sub", "Sub"), ("range", "Ranged", "Ranged"), ("ammo", "Ammo", "Ammo"),
    ("head", "Head", "Head"), ("neck", "Neck", "Neck"), ("ear1", "Ear 1", "Ear"), ("ear2", "Ear 2", "Ear"),
    ("body", "Body", "Body"), ("hands", "Hands", "Hands"), ("ring1", "Ring 1", "Ring"), ("ring2", "Ring 2", "Ring"),
    ("back", "Back", "Back"), ("waist", "Waist", "Waist"), ("legs", "Legs", "Legs"), ("feet", "Feet", "Feet"),
]
SLOT_LABEL = {sid: label for sid, label, _ in GEAR_SLOTS}
SLOT_ITEM = {sid: item_slot for sid, _, item_slot in GEAR_SLOTS}

# The item slots, for the owned-gear grid (both ears share "Ear", both rings "Ring").
ITEM_SLOTS = ["Main", "Sub", "Ranged", "Ammo", "Head", "Neck", "Ear", "Body",
              "Hands", "Ring", "Back", "Waist", "Legs", "Feet"]

# Two-handed weapons leave no room for a shield in Sub.
TWO_HANDED = {"Great Sword", "Great Axe", "Scythe", "Polearm", "Great Katana", "Staff", "Hand-to-Hand"}
ONE_HANDED = ["Dagger", "Sword", "Axe", "Club", "Katana"]
# Jobs whose Dual Wield trait lets a one-handed weapon go in Sub: job -> level the trait starts.
DUAL_WIELD = {"NIN": 10}

# Race and sex, as the game offers them: Mithra are only female and Galka only male (v0.3.1).
RACES = [("Hume", "Male"), ("Hume", "Female"), ("Elvaan", "Male"), ("Elvaan", "Female"),
         ("Tarutaru", "Male"), ("Tarutaru", "Female"), ("Mithra", "Female"), ("Galka", "Male")]
SINGLE_SEX = {"Mithra", "Galka"}


def race_label(race: str | None, sex: str | None) -> str:
    """"Hume (male)", "Mithra"; empty when not set."""
    if not race:
        return ""
    return race if race in SINGLE_SEX else f"{race} ({(sex or '').lower()})"


def race_id(race: str, sex: str) -> str:
    return f"{race}-{sex}"


RACE_IDS = {race_id(r, s): (r, s) for r, s in RACES}
