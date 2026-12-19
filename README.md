# HXIHelper

A companion app for [HorizonXI](https://horizonxi.com) players. It runs quietly on your own computer and
you use it in your web browser. It collects game reference data from the
[HorizonXI wiki](https://horizonffxi.wiki) so you can search it offline:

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
- **Missing items:** the wiki's tables leave a few items out. Paste an item's wiki page address
  into **Missing an item?** (on Weapons / Armor, or in a character's gear search) to add it.
- **Profile:** your characters, with their race and sex, each job's level, general and job merits, the gear they own,
  shown as one tab per slot (add it from a slot's tab or with **I have this** on any item page) and named gearsets built
  from that gear.
- **Gearset helpers:** each gearset shows its total stats, and **Suggest gear** (Weapon skill…, Evasion, Haste or PDT) suggests
  the best of a character's own gear for a chosen weapon skill, evasion, haste or less physical damage taken.
- **Export / Import:** **⇩ Export** saves all the wiki data to one .zip file (with a timestamp file inside) that another copy of HXIHelper can
  load instead of downloading everything (your characters and notes aren't included).
- **Private notes** on any page, and your own **out-of-era** flag for any item. Both stay on your computer.
- **Sortable tables:** click a column heading to sort by it, and click again to reverse the order.
- **Feedback:** **✉ Feedback** opens a short Google Form in a new tab for reporting a problem or suggesting an idea.

## Install

1. Download `HXIHelper-Setup-x.y.z.exe` from the
   [Releases page](https://github.com/cgsteib/HXIHelper/releases/latest).
2. Run it. No administrator rights are needed.
   - Windows may say **"Windows protected your PC"** because the installer isn't code-signed.
     Click **More info**, then **Run anyway**.
3. HXIHelper opens in your browser at `http://127.0.0.1:8642/`. Look for its icon in the system tray
   (by the clock): right-click it for **Open** and **Quit**.

### The first download is slow, on purpose

HXIHelper follows the wiki's request to wait **10 seconds between pages** and downloads one page at a time.
- **Recipes, item lists and jobs:** about 15 minutes. After that, everything is browsable.
- **Item details** (where to get each item, desynthesis…): about **17 hours** the first time, in the
  background while HXIHelper runs. If you quit, it carries on where it left off next time. Opening an
  item moves it to the front of the queue.
- **Job explanations** (abilities, traits, spells): about **2.5 hours** the first time, also in the
  background. Opening a job moves its pages to the front of the queue.
- **The quick way:** **⟳ Update › From HXIHelper Resources** (the default) downloads a ready-made data file
  instead, in about a minute, whenever it's newer than the data you have.
- **Later updates from the wiki** (**⟳ Update › From the wiki**) only download pages that changed since last time.

## Your data

Everything is stored in `%LOCALAPPDATA%\HXIHelper`:

| File | What it holds |
|---|---|
| `user.db` | Your notes, out-of-era choices and settings. Wiki updates never touch it. |
| `wiki.db` | Downloaded wiki data. It can always be downloaded again. |
| `config.json` | Settings such as the port (`8642`). Edit it if another program uses that port. |
| `logs\` | Log files, useful if something goes wrong. |

Reinstalling or upgrading keeps this folder. Uninstalling asks whether to delete it.

HXIHelper only listens on `127.0.0.1`, so other devices can't reach it. Its only network traffic is to
the wiki, plus a once-a-day check of this repository's Releases page so it can tell you about a new
version. It never installs updates by itself.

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
