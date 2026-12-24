"""HXIHelper - a local companion app for HorizonXI players."""

__version__ = "0.4.6"

APP_NAME = "HXIHelper"
WIKI_BASE = "https://horizonffxi.wiki"
GITHUB_REPO = "cgsteib/HXIHelper"
# Feedback (v0.3.5): the owner's Google Form "HXIHelper Feedback Form" (Drive: FFXI > HXIHelper). Its
# answers go to the "HXIHelper Feedback" spreadsheet next to it, one row per submission.
FEEDBACK_FORM = "https://docs.google.com/forms/d/e/1FAIpQLSe4v2zyEDdrqIz3Yu4xFKs1c9KmMyBSF1mib2ho_DMhMVJt-A/viewform"
FEEDBACK_VERSION_FIELD = "entry.1895011805"     # the "HXIHelper version" question, filled in for the user
USER_AGENT = f"HXIHelper/{__version__} (+https://github.com/{GITHUB_REPO}; personal HorizonXI helper)"
