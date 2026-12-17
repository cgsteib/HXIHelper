"""Jobs module (spec §5.4)."""

# The 18 jobs available on HorizonXI: (abbreviation, wiki page title).
JOBS = [
    ("WAR", "Warrior"), ("MNK", "Monk"), ("WHM", "White_Mage"), ("BLM", "Black_Mage"),
    ("RDM", "Red_Mage"), ("THF", "Thief"), ("PLD", "Paladin"), ("DRK", "Dark_Knight"),
    ("BST", "Beastmaster"), ("BRD", "Bard"), ("RNG", "Ranger"), ("SAM", "Samurai"),
    ("NIN", "Ninja"), ("DRG", "Dragoon"), ("SMN", "Summoner"), ("BLU", "Blue_Mage"),
    ("COR", "Corsair"), ("PUP", "Puppetmaster"),
]
JOB_TITLES = dict(JOBS)
JOB_BY_NAME = {title.replace("_", " ").lower(): abbr for abbr, title in JOBS}

# Magic categories whose members are spells (each under 200 pages: no paging needed).
MAGIC_CATEGORIES = [
    "Category:White_Magic", "Category:Black_Magic", "Category:Songs",
    "Category:Ninjutsu", "Category:Summoning_Magic", "Category:Blue_Magic",
]
# Which categories hold a job's spells, used to download the right pages first
# when someone opens that job before its spells have arrived.
JOB_MAGIC = {
    "WHM": ["Category:White_Magic"], "BLM": ["Category:Black_Magic"],
    "RDM": ["Category:White_Magic", "Category:Black_Magic"], "PLD": ["Category:White_Magic"],
    "DRK": ["Category:Black_Magic"], "BRD": ["Category:Songs"], "NIN": ["Category:Ninjutsu"],
    "SMN": ["Category:Summoning_Magic"], "BLU": ["Category:Blue_Magic"],
}
PET_JOBS = {"SMN", "BST", "PUP", "DRG"}

JOBS_PAGE = "Category:Jobs"  # job icons
PET_COMMANDS_PAGE = "Category:Pet_Commands"
BLOOD_PACT_PAGE = "Blood_Pact"
FAMILIARS_PAGE = "Category:Familiars"
MANEUVERS_PAGE = "Maneuvers"
AUTOMATON_PAGE = "Automaton"
MERITS_PAGE = "Category:Merit_Points"

# Job-page skill names -> Weapons / Armor weapon-type categories.
WEAPON_SKILL_CATEGORIES = {
    "Hand-to-Hand": "Hand-to-Hand", "Dagger": "Daggers", "Sword": "Swords",
    "Great Sword": "Great_Swords", "Axe": "Axes", "Great Axe": "Great_Axes", "Scythe": "Scythes",
    "Polearm": "Polearms", "Katana": "Katana", "Great Katana": "Great_Katana", "Club": "Clubs",
    "Staff": "Staves", "Archery": "Archery", "Marksmanship": "Marksmanship", "Throwing": "Throwing",
}

DEFAULT_MERIT_COSTS = {"1": [1, 2, 3, 4, 5], "2": [3, 4, 5, 5, 5], "max_per_item": 5, "max_per_group": 10}

# Skill ranks, best first (spec §5.4: weapons are listed in this order).
RANK_ORDER = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D", "E", "F", "G"]


def rank_key(rank: str) -> int:
    rank = (rank or "").strip().replace("\u2212", "-")
    return RANK_ORDER.index(rank) if rank in RANK_ORDER else len(RANK_ORDER)
