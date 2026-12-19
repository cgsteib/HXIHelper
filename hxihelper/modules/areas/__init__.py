"""Areas: regions and their zones, from the HorizonXI wiki (spec §5.6, v0.4.0)."""

AREAS_PAGE = "Category:Areas"

# Blocks of Category:Areas the wiki hides on HorizonXI (later expansions): skipped.
HIDDEN_ERA_CLASSES = {"wotg", "soa"}

# Sections of Category:Areas' zone lists, in page order.
SECTIONS = ["The Middle Lands", "The Aradjiah Continent", "Other Areas"]

KIND_LABELS = {"cities": "Nations and cities", "region": "Regions", "other": "Other areas"}
KIND_SINGULAR = {"cities": "Nation or cities", "region": "Region", "other": "Other areas"}
