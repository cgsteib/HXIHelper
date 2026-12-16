"""Weapons / Armor module (spec §5.2)."""

# Slot/type category pages whose tables list every item (spec §5.2 data source).
# category title -> (kind, slot, weapon type)
WEAPON_TYPES = {
    "Archery": "Archery",
    "Axes": "Axe",
    "Clubs": "Club",
    "Daggers": "Dagger",
    "Great_Axes": "Great Axe",
    "Great_Katana": "Great Katana",
    "Great_Swords": "Great Sword",
    "Hand-to-Hand": "Hand-to-Hand",
    "Katana": "Katana",
    "Marksmanship": "Marksmanship",
    "Polearms": "Polearm",
    "Scythes": "Scythe",
    "Staves": "Staff",
    "Swords": "Sword",
    "Throwing": "Throwing",
}
RANGED_TYPES = {"Archery", "Marksmanship", "Throwing"}
ARMOR_SLOTS = {
    "Head": "Head",
    "Body": "Body",
    "Hands": "Hands",
    "Legs": "Legs",
    "Feet": "Feet",
    "Neck": "Neck",
    "Waist": "Waist",
    "Back": "Back",
    "Earrings": "Ear",
    "Rings": "Ring",
    "Shields": "Sub",
}
SLOTS = ["Main", "Sub", "Ranged", "Ammo", "Head", "Body", "Hands", "Legs", "Feet",
         "Neck", "Waist", "Back", "Ear", "Ring"]
JOBS = ["WAR", "MNK", "WHM", "BLM", "RDM", "THF", "PLD", "DRK", "BST", "BRD", "RNG", "SAM",
        "NIN", "DRG", "SMN", "BLU", "COR", "PUP", "DNC", "SCH"]
