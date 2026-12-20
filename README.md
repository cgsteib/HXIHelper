# HXIHelper

A companion app for [HorizonXI](https://horizonxi.com) players. I built it to make it easier to analyze
information about the game, in three steps:

1. **Bring the information together.** Pull what's relevant from different sources into one place. It
   starts with the [HorizonXI wiki](https://horizonffxi.wiki); the open-source server code HorizonXI is
   built on comes next, and other sources can be added if they help.
2. **Analyze it.** With the data at hand, add features for specific questions, such as which of a
   character's own gear makes the best set for a weapon skill. That could be worked out by hand, but
   building it into the app makes it much faster.
3. **Automate it.** Over time, have the app look at new information and point out what matters,
   instead of relying on finding it yourself. For example, when new gear is released, check every
   gearset you have and tell you if a new piece would beat one you're using.

What it does so far:

- **Crafting Recipes:** every recipe for Alchemy, Bonecraft, Clothcraft, Cooking, Goldsmithing,
  Leathercraft, Smithing and Woodworking. Browse by craft and level, or search by what a recipe makes
  or uses.
- **Fishing:** every fish with its skill level, where to catch it, which bait and rods work (and which
  rods may break), and the recipes that use it. Search by fish, bait, place or rod.
- **Weapons / Armor:** stats, level, jobs and races for every item, and how to get it: crafted (linked
  to the recipe), sold by an NPC (price, NPC, zone and map grid), dropped by a mob (name, level, zone),
  or a quest or mission reward. Desynthesis results and HorizonXI-specific changes are included too.
- **Jobs:** a grid of every job with its picture from the wiki. For every job, its abilities, traits and spells (with level, MP, casting time and element),
  weapons ordered by skill rank (each a collapsible panel with a link to the weapons it can use and that type's weapon skills), the full
  skill-cap table, merits with their point costs, and pet commands for Summoner, Beastmaster and Puppetmaster.
- **Areas:** every region, nation and zone, as the wiki groups them: each region's outpost, and for each zone
  its type, connections (with map grid squares), maps, hobbies, requirements and more.
- **Items:** every item named in a recipe, a mob's drops or a zone's fishing, with everywhere it comes from
  (mobs, fishing, recipes) and every recipe that uses it.
- **Mobs:** every monster from the zone pages: for each zone it lives in, its level, drops, steal, family and
  notes. Each zone page lists its mobs and its fishing too.
- **Missing items:** the wiki's tables leave a few items out. Paste an item's wiki page address
  into **Missing an item?** (on Weapons / Armor, or in a character's gear search) to add it.
- **Profile:** your characters, with their race and sex, each job's level, general and job merits, the gear they own,
  shown as one tab per slot (add it from a slot's tab or with **I have this** on any item page) and named gearsets built
  from that gear.
- **Gearset helpers:** each gearset shows its total stats, and **Suggest gear** (Weapon skill…, Evasion, Haste or PDT) suggests
  the best of a character's own gear for a chosen weapon skill, evasion, haste or less physical damage taken.
- **⟳ Update** downloads the latest ready-made data file (HXIHelper Resources) when it's newer than yours.
- **Private notes** on any page, and your own **out-of-era** flag for any item. Both stay on your computer.
- **Sortable tables:** click a column heading to sort by it, and click again to reverse the order.
- **Feedback:** **✉ Feedback** opens a short Google Form in a new tab for reporting a problem or suggesting an idea.

## How it works

HXIHelper is a small web server that runs on your own computer. You use it in your web browser, at
`http://127.0.0.1:8642/`, but nothing leaves your computer except the downloads described under
[Your data](#your-data), and other devices can't reach it.

- Starting HXIHelper (from the Start menu, or a desktop shortcut if you chose one) starts the server
  and opens it in your browser. Starting it again while it's running just opens the browser again.
- While it runs, its icon sits in the system tray by the clock. Right-click the icon for
  **Open HXIHelper** and **Quit**.
- Closing the browser tab doesn't stop it. **Quit** from the tray icon does.

## Install

1. Download `HXIHelper-Setup-x.y.z.exe` from the
   [Releases page](https://github.com/cgsteib/HXIHelper/releases/latest).
2. Run it. No administrator rights are needed.
   - Windows may say **"Windows protected your PC"** because the installer isn't code-signed.
     Click **More info**, then **Run anyway**.
3. HXIHelper opens in your browser. On the first run, click **Download data now** to get the data
   from HXIHelper Resources. It takes about a minute. After that, **⟳ Update** at the top gets newer
   data whenever it's published.

## Updating or uninstalling

**Quit HXIHelper first**: right-click its tray icon and choose **Quit**. The installer and the
uninstaller can't replace or remove it while it's running, and ask you to close it.

- **To update**, run the newer `HXIHelper-Setup-x.y.z.exe` from the
  [Releases page](https://github.com/cgsteib/HXIHelper/releases/latest). Your characters, notes and
  data are kept.
- **To uninstall**, find **HXIHelper** in Windows **Settings › Apps** and choose **Uninstall**. It then asks
  whether to delete your data too (characters, notes, settings and downloaded data). The answer is
  **No** unless you choose otherwise.

## Your data

Everything is stored in `%LOCALAPPDATA%\HXIHelper`:

| File | What it holds |
|---|---|
| `user.db` | Your characters, notes, out-of-era choices and settings. Updates never touch it. |
| `wiki.db` | The game data, from HXIHelper Resources or the wiki. It can always be downloaded again. |
| `config.json` | Settings such as the port (`8642`). Edit it if another program uses that port. |
| `logs\` | Log files, useful if something goes wrong. |

HXIHelper only listens on `127.0.0.1`, so other devices can't reach it. Its only network traffic is
downloading data (from HXIHelper Resources on Google Drive, or from the wiki and [LandSandBoat](https://github.com/LandSandBoat/server)'s drop rates on GitHub if you use Data tools), plus a
once-a-day check of this repository's Releases page so it can tell you about a new version. It never
installs updates by itself. **✉ Feedback** opens a Google Form in your browser; HXIHelper sends nothing
itself. Zone maps on the Areas tab are shown straight from the wiki when you open a zone.

For whoever maintains HXIHelper Resources: the diamond at the right end of the footer opens **Data tools**,
with **Export wiki data** and **Update from the wiki** (slow, one page every 10 seconds, as the wiki asks;
it then downloads LandSandBoat's drop rates, about 60 MB the first time and only changed zones after that).

## Development

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
python -m hxihelper --no-tray          # run from source
python -m pytest                       # parser, client and end-to-end tests
```

Use `--data-dir some\folder` to keep test data separate, and `--port` to use another port.

`Spec.md` is the living specification. Update it in the same change as any change in behaviour.

### Layout

| Path | Role |
|---|---|
| `hxihelper/wiki/` | The only code that talks to the wiki: robots.txt, the crawl delay, the priority queue, sitemaps |
| `hxihelper/modules/crafting/` | Crafting Recipes: parser, storage, pages |
| `hxihelper/modules/fishing/` | Fishing: parser, storage, pages |
| `hxihelper/modules/equipment/` | Weapons / Armor: list and item-page parsers, the slow details download, pages |
| `hxihelper/web/` | aiohttp server, Jinja templates, CSS/JS |
| `hxihelper/userdata.py` | Notes, out-of-era overrides, settings (`user.db`) |
| `packaging/` | PyInstaller spec, Inno Setup script, icon generator, local build script |
| `tests/fixtures/` | Saved wiki HTML the parsers are tested against |

### Releasing

1. Decide on the new version number (it only changes with the owner's approval) and set
   `__version__` in `hxihelper/__init__.py`.
2. Commit and push to `main`.
3. On GitHub, open **Releases → Draft a new release**, create the tag `vX.Y.Z` on `main`, give it a
   title, and publish it.
4. The **Release** workflow tests the code, builds the installer on Windows, and attaches it to that
   release, adding install instructions below your notes. Running copies of HXIHelper will mention
   the new version within a day.

To build an installer on your own PC instead, install [Inno Setup 6](https://jrsoftware.org/isdl.php)
and run `powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1`.
