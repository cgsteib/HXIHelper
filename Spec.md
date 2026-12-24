# HXIHelper — Specification

> Living document. Update it in the same step as any change in behaviour.
> All decisions so far are confirmed (see §7). New suggestions are marked **(proposed)** until agreed.

## 1. Purpose

HXIHelper is a desktop companion app for players on **HorizonXI**, a private Final Fantasy XI
server. It brings game reference data into one place and makes it quick to search
offline. It also leaves room for player-specific tools to be added over time.

**Audience:** mainly the author, with the option to share it with a few friends. That means:
- Nobody should need developer tools or the command line to install or use it.
- Installing per user must not require administrator rights.
- First run explains itself: the database starts empty, and the app offers to download the data.
- Each install works on its own: no accounts, no central server, and no data sent anywhere. The
  only network requests are to the wiki and a once-a-day check of GitHub for a new version (§4).
- It will not be distributed publicly, so a paid code-signing certificate isn't required. Friends
  may see a Windows SmartScreen warning the first time they run the installer, and the install
  instructions should say how to get past it.

## 2. Scope

HXIHelper is built from **modules**, and each module is one feature area. Modules are added one
at a time and extended as needs grow. Each new module, and each change to an existing one, goes
into this spec before it is implemented.

| Module | Status | Summary |
|---|---|---|
| Crafting Recipes | Built | Browse and search all synthesis recipes (see §5.1) |
| Weapons / Armor | Built | Equipment details, stats and how to obtain each item (see §5.2) |
| Fishing | Built | Every fish with its skill level, where to catch it, bait and rods (see §5.3) |
| Jobs | Built (v0.2.0; layout changes in v0.2.1 and v0.2.2) | Each job's abilities, traits, spells, weapons and weapon skills (see §5.4) |
| Profile | Built (v0.2.2; layout v0.2.5; stat totals v0.2.6; weapon-skill suggestions v0.3.0) | The user's characters: jobs and levels, merits, owned gear and gearsets (see §5.5) |

App-wide features that every module gets are described in §5.0: private notes, the out-of-era
flag, and sortable tables.

## 3. Technical constraints

- **Delivery:** shipped as an **installer**. Installing it sets up everything needed to run
  HXIHelper; the user doesn't have to install Python or any other dependency separately.
- **Interface:** HXIHelper runs a **local web server**, and the user works with it in their own web
  browser. There is no native desktop UI.
- **Platform:** Windows is the primary platform
- **Language:** Python 3.10+ for the server
- **Concurrency:** asyncio throughout the server. Network I/O, such as wiki requests, is async, and
  blocking or CPU-bound work (HTML parsing, SQLite) goes through `asyncio.to_thread`, so requests
  are never stalled by a long job.
- **Web server:** `aiohttp`, which also serves as the HTTP client for wiki downloads. Pages are
  rendered on the server, with a little JavaScript where it helps (e.g. live job progress), rather
  than a separate JavaScript front-end application.
- **Storage:** local SQLite in a per-user data folder (`%LOCALAPPDATA%\HXIHelper`), kept separate
  from the install folder so that reinstalls and upgrades keep the data. Two databases:
  - **Reference data** (`wiki.db`): everything downloaded from the wiki. It can always be rebuilt
    by downloading again, and refreshes may rewrite it freely.
  - **User data** (`user.db`): anything the user creates, such as notes and out-of-era overrides.
    Wiki refreshes never modify or delete it.
- **Dependencies:** kept minimal and bundled by the installer

## 4. Architecture

- **Server:** an async Python web server that serves the browser UI and a JSON API the UI calls.
  It listens on `127.0.0.1` **only**: HXIHelper is used on the computer it is installed on and is
  never reachable from other devices. It uses port 8642 by default, configurable in `config.json` in
  case of a clash. Requests must carry the `127.0.0.1`/`localhost` host name, and anything that
  changes data must carry an `X-HXIHelper` header, so other websites open in the browser can't use it.
- **Browser UI:** pages served by the local server. Each module gets its own section of the UI, with
  shared navigation, notifications and progress display for background jobs.
- **Launching:** starting HXIHelper (Start-menu shortcut) starts the server and opens the user's
  default browser at the app's address. If it is already running, launching it again just opens the
  browser. A system-tray icon offers Open and Quit.
- **Module contract:** each module provides its API routes, its UI pages, its database tables, and
  an optional "update data" job. Modules do not reach into each other's tables directly.
- **Cross-module links:** modules refer to each other's content by item name, through the other
  module's lookup API and page URLs. For example, a craftable weapon links to its recipe in Crafting
  Recipes, and a recipe links back to the item's page in Weapons / Armor. A link whose target
  module has no data yet is shown as plain text.
- **Shared wiki client:** a single async HTTP client for horizonffxi.wiki, used by every module. It
  is the only code that talks to the wiki, and it enforces the rules in §6 "Respecting the wiki":
  robots.txt, the crawl delay, one request at a time, retries with backoff, a User-Agent that
  identifies the app, and 404 handling. Requests are queued, and an on-demand request from the user
  (see §5.2) can jump the queue but never the delay.
- **Refreshing:** downloads start only when the user clicks **Update**. *(v0.3.6)* **⟳ Update** in
  the header does one thing: update from HXIHelper Resources. Updating from the wiki is in the
  hidden **Data tools** dialog (see below). (v0.3.3–v0.3.5 showed both as a menu under ⟳ Update.)
  - **From HXIHelper Resources** (⟳ Update). The owner publishes an export (see Export / Import below) as two shared Google
    Drive files: `timestamp` and the export .zip. HXIHelper first downloads `timestamp`
    (file id `1vbM_sJ3-jnB3gnJJ_0AqP0GuL7y9fy4H`) and compares it with the date of the data it
    has. Only if Resources is newer does it download the .zip (file id
    `1O4E0hfFDPl_IZaZEA4tbl1HDa6S94yuQ`; either the export .zip or the `wiki.db` taken out of
    it) and load it (the loader that was Import wiki data before v0.3.6): all wiki
    data is replaced, the user's own data is untouched, and downloads in progress stop.
    - "The date of the data it has" is when the last update of any kind was made: the
      timestamp of the last Resources update or imported export, or the time the last wiki
      update finished, whichever was last (stored as `data_timestamp` in `wiki.db`'s meta table;
      copies from before v0.3.3 use the last wiki update or import date). So data already newer
      than Resources (e.g. a wiki update since) is never replaced by older data.
    - Downloads use `drive.usercontent.google.com/download?id=…&export=download&confirm=t`. When
      Google Drive answers with its "can't scan this file for viruses" page instead of the file,
      HXIHelper submits that page's download form once. These requests go to Google, not the
      wiki, so the wiki's crawl delay doesn't apply.
    - If it's already up to date, the progress bar says so with both dates. If the timestamp
      can't be read, Google Drive can't be reached, or the file can't be loaded, the update stops
      with the reason and the existing data is kept.
  - **Update from the wiki** (in Data tools): the update described below.
  - Either one runs as the same "update" job, so only one runs at a time; ⟳ Update shows
    "Updating…" and is disabled meanwhile. On a fresh install, the start page offers only
    **Download data now**, which uses Resources.
  - An unfinished first pass of the wiki download resumes automatically when HXIHelper starts.
    Automatic scheduled refreshes may be added later.
- **Change detection:** the wiki publishes sitemaps, rewritten daily, that list every article and
  category page with its last-edit date (`<lastmod>`). A refresh downloads the sitemaps first (two
  compressed files), compares each page's date with the date stored when that page was last
  fetched, and re-fetches only pages that are new or have changed since. HXIHelper records, for
  every page it fetched: the URL, the sitemap `lastmod`, when it was fetched, and the revision id
  from the page (`wgCurRevisionId`).
  - **Limitation:** some pages build their tables from other pages, e.g. a category page listing
    all items in a slot, or a recipe list. Their `lastmod` changes only when that page itself is
    edited, not when the items it lists are. These list pages are few, so a refresh always
    re-fetches them.
  - The HTTP `Last-Modified` header is **not** used. It reflects when the wiki's cache rendered the
    page, not when it was edited.
- **Data tools** *(v0.3.6)*: the diamond icon at the right end of the footer line is a button
  with no look of its own (no border, no tooltip; it shows a focus ring for keyboard users). It
  opens the **Data tools** dialog, for the owner keeping HXIHelper Resources up to date, with
  **Export wiki data** and **Update from the wiki**. Esc, **Close** or a click outside it closes
  it; choosing either option closes it too.
- *(v0.3.6)* Files under `/static/` (scripts, styles, pictures) are sent with
  `Cache-Control: no-cache`, so the browser checks for a newer copy each time (a quick "not
  modified" when unchanged). Before, a browser could keep using a script it had saved under the
  same `?v=<version>` address after the file changed within one version.
- **Export / Import of the wiki data** *(v0.3.0; v0.3.6: Export moved to Data tools, Import
  removed)*. Before v0.3.6 an **⇩ Export** button to the right of **⟳ Update** opened a menu:
  - **Export wiki data** downloads everything HXIHelper has from the wiki as one file,
    `HXIHelper-wiki-data-<date>.zip`: recipes, fish, weapons and armor with their item pages,
    weapon skills, jobs and their pages, job pictures, and the page dates. The .zip holds
    `wiki.db`, a copy of the wiki database taken as a consistent snapshot (safe while downloads are
    running), and *(v0.3.2)* a file named `timestamp` containing the date and time of the export
    (one line, e.g. `2026-12-18T23:05:12+00:00`). The user's own data (characters, notes,
    out-of-era choices, settings) is never included. (v0.3.0 and v0.3.1 exported a
    gzip-compressed `.hxidata` file with the database alone; Import still accepts those.)
    *(v0.3.4)* Import also accepts the `wiki.db` taken out of an export's .zip. It's
    recognised as an export by the `hxi_export` table inside it, so any other database is
    still refused.
  - *(Removed in v0.3.6, with the start page's "Load from an export file" and the
    `/api/wiki-data/import` route; its loader stays, for Update from Resources.)*
    **Import wiki data…** loaded such a file in place of this copy's wiki data. It asks first, then
    stops any download in progress and replaces the wiki tables in one step. A failed import
    changes nothing. The user's own data is untouched.
  - A fresh install's start page also offers **Load from an export file**, as an alternative to
    the long first download.
  - Because the page dates come with the data, an Update after an import downloads only pages
    edited since the export was made. Downloads that were still pending in the export carry on in
    the background.
  - Items the user added from their wiki page (§5.2) stay: they're put back after an import, and
    any whose page isn't in the file is downloaded again.
  - The file is checked before anything is replaced: something that isn't an HXIHelper export, or
    a damaged one, is refused with a message. An export from a newer version imports the tables
    and columns this version knows; an older export leaves tables it doesn't have as they are.
- **Background jobs:** long tasks such as a wiki refresh run on the server as background jobs. The
  browser can follow their progress and cancel them. A job keeps running if the page is closed or
  reloaded. A failed or cancelled refresh leaves the existing data unchanged.
- **Tests on every push** *(v0.3.1)*: run on both Linux and Windows. The installer is built on
  Windows, so Windows-only problems are caught when code is pushed, not when a release is built.
  (v0.3.0's first installer build failed on a Windows-only timing difference: Windows' timer can
  end a wait up to ~15.6 ms early. The wiki client now re-checks the clock after waiting, so the
  crawl delay is never cut short, on any system.)
- **Builds and releases:** the project lives in the public GitHub repository
  [`cgsteib/HXIHelper`](https://github.com/cgsteib/HXIHelper). GitHub Actions builds the Windows
  installer and attaches it to a GitHub Release for each version. Code is pushed to the repository
  only when the owner says so.
- **Versioning:** the app is at version 0.4.6 (the owner approved it for Dual Wield, ranged sets and weapons in the suggestions, the next patch version). The version number changes only when the owner
  approves it; any proposed change of version is asked about first, never made as part of other
  work.
- **App updates:** HXIHelper checks the repository's latest release, at most once a day and only
  while running, and tells the user when a newer version is available, with a link to download it.
  It never downloads or installs updates by itself.
- **Packaging:** the installer bundles the Python runtime and dependencies. It adds Start-menu
  entries and an uninstaller, and the uninstaller leaves the user's data folder alone unless asked
  to remove it.

## 5. Modules

### 5.0 App-wide features (all modules)

**Footer** *(v0.3.6)*
- Every page ends with one line: "HXIHelper <version> · data from horizonffxi.wiki (a link) · runs
  only on this computer", with HXIHelper's diamond icon (the one next to "HXIHelper" at the top
  left), 16 px, on each side of it.

**Feedback** *(v0.3.5)*
- A **✉ Feedback** button at the right of the header, after ⟳ Update, on every page. It opens
  the owner's Google Form, **HXIHelper Feedback Form** (Drive: My Drive › FFXI › HXIHelper), in a
  new browser tab.
- The form asks for:
  - the person's **email**, typed in (Google Forms' "Responder input", so no Google account is
    needed), for contact;
  - **what kind of feedback** it is: "Bug / trouble ticket" or "Use case suggestion" (required);
  - a **description** of the problem or idea (required, paragraph);
  - the **HXIHelper version**, which the button fills in (a pre-filled form link,
    `entry.1895011805=<version>`), and the person can change.
- Each submission is appended as a new row at the end of the **HXIHelper Feedback** spreadsheet
  next to the form (Google Forms' linked responses sheet), with the time it was sent.
- The form address and the version question's field id are in `hxihelper/__init__.py`
  (`FEEDBACK_FORM`, `FEEDBACK_VERSION_FIELD`). HXIHelper sends nothing itself: the person fills
  in and submits the form in their browser.

**Private notes**
- The user can add a private note on **any page** in the app: an item, a recipe, a fish, a craft's
  recipe list, a module's main page, and so on.
- A note is plain text, with line breaks kept and web links made clickable. It saves
  automatically as the user types; there is no Save button.
- Notes are only stored on this computer, in the user-data database. They are never sent anywhere
  and never touched by wiki refreshes.
- Each page shows its note in the same place, e.g. a "My notes" panel, collapsed when empty.
- A **My Notes** page lists every note, newest first, with a link to the page it belongs to, and
  can be searched **(proposed, not built)**.
- Notes are attached to **what a page shows**, not its exact URL. For example, a note on Bronze
  Sword stays with Bronze Sword whatever search or filter led there. Each page type defines a
  stable key, such as `item:Bronze Sword`, `recipe:<signature>` or `craft-list:Smithing`.
- If a refresh removes or renames what a note was attached to, the note is kept. My Notes lists
  it as "no longer matches a page", and the user can delete it.
- Export and import of notes and overrides as a single file, for backup or moving to another
  computer **(proposed, not built)**.

**Out-of-era flag**
- Every item has an **out-of-era** flag. It controls the label and whether the item is hidden by
  default. Out-of-era items are hidden unless the user switches on "Show out-of-era items".
- **Default:** taken from the wiki. The flag is **off** unless the wiki marks the item as out of
  era or as not yet available (e.g. "Upcoming: Patch 2.4"; see §5.2 Data rules).
- **User override:** on any item, the user can switch the flag on or off for their own copy of
  the app. The override:
  - is stored in the user-data database and survives refreshes, reinstalls and upgrades;
  - always wins over the wiki's marking;
  - is shown as such, e.g. "Out of era (set by you)" versus "Out of era (per wiki)";
  - can be reset to the wiki's value.
- Overrides apply only to this installation. Friends' copies have their own.
- Where an out-of-era item appears inside other content, e.g. as a recipe result or ingredient,
  it is still shown but carries the label, so recipes are never silently incomplete
  **(proposed; currently such items show in recipes without the label)**.

**Sortable tables**
- Every table of results can be sorted by any of its columns: the recipe lists, fishing, weapons
  and armor, and the smaller tables on detail pages (merchants, drops).
- Clicking a column heading sorts by that column. Clicking the same heading again **reverses the
  direction** (ascending ⇄ descending). An arrow (▲/▼) on the heading shows the current column and
  direction.
- Sorting covers the whole list, not just what's on screen.
- Numbers sort as numbers, and levels like `6+`, `~64` or `54-55` sort by their first number.
  Blank or unknown values ("?") go last in both directions.
- Each list keeps its usual default order (lowest level first, then name) until the user picks
  another.
- The chosen sort is part of the page's address, so Back, links and bookmarks keep it.
- How it works: the big lists are sorted by the server before the 3,000-row display limit, so a
  sort really covers the whole list (`?sort=level&dir=desc`), and the page says when a list was
  cut short. Small tables on detail pages are sorted in the browser, and their sort is kept after
  the `#` in the address (e.g. `#sort-merchants=1.desc`).

### 5.1 Crafting Recipes

Carried over from the HorizonCraftDB prototype; expected to be refined.

**Requirements**
- Covers Alchemy, Bonecraft, Clothcraft, Cooking, Goldsmithing, Leathercraft, Smithing and
  Woodworking. Fishing has its own module (§5.3).
- Browse the recipes for one craft, sorted by skill level, with a level-range filter.
- Search by the item produced, by an ingredient used, or by either; exact or partial match.
- Recipe detail shows the crystal, every craft requirement with its level, ingredients with quantities,
  HQ results, required key items or support (Trituration, Tanning, …), expansion, and links to the wiki.
- Clicking an ingredient lists the recipes that use it, and there is a link to recipes that make it.
  The browser's Back button works (each search or recipe view has its own URL).
- A full refresh is about 24 page requests. At the wiki's crawl delay (§6) that takes roughly
  4–5 minutes.

**Data source (as observed 2026-12-14)**
- `Category:<Craft>/All_Recipes` holds one `table.horizon-table` per skill band, each with an
  `<h3>` heading. `Category:<Craft>/Veteran+` and `/Unknown` can contain extra rows.
- Synthesis columns: Item / Crystal / Ingredients / HQ / Cap. Columns are matched by header text,
  not position.
- The Item cell contains `<dl><dd>` for other craft requirements ("Woodworking (10), Smithing (4)")
  or a key-item technique. A key-item `<dd>` can also appear in the Crystal cell.
- **Cap** is the level for that page's craft. A row class ending in `-alt` means that craft is a
  sub-craft for the recipe.
- Levels can look like `6+`, `~64`, `54-55`, `(5+?)`, or an "Information Needed" icon (unknown).
- Quantities are written as `Name x3`. HQ is either `HQ1:/HQ2:/HQ3:` lines or a single item.
- `action=raw`, Special:CargoTables and the API are disallowed by the wiki's robots.txt. Use
  rendered pages only.

**Data rules**
- The same recipe appears on each of its crafts' pages. Rows are merged by signature: result,
  quantity, crystal, and ingredients with quantities.
- The main craft is the one with the highest required level. Ties go to the page where the row
  isn't marked `-alt`.

### 5.2 Weapons / Armor

**Requirements**
- Covers all weapons and armor, including shields and accessories (neck, ear, ring, back, waist).
- Viewing an item shows:
  - **Name**
  - **Equipment slot**, e.g. Main, Sub, Ranged, Ammo, Head, Body, Hands, Legs, Feet, Neck, Waist,
    Back, Ear, Ring. Weapons also show their weapon type (Sword, Club, …).
  - **Level** required to equip it
  - **Stats**: for weapons, damage and delay as well as other bonuses; for armor, DEF and bonuses
    such as `DEX +3` or `Evasion +10`
  - **Jobs and races** that can equip it
  - **Acquisition**: every known way to obtain it, as listed below
  - **Horizon changes**: the wiki's notes on how HorizonXI differs from retail for this item, if any
  - **Desynthesis**: if the item can be desynthesized, what it breaks down into, with the crystal,
    the craft and skill level required, and the results including HQ results
- Acquisition types:
  - **Craftable:** links to the recipe in Crafting Recipes (§5.1). If there are several recipes,
    all of them are listed.
  - **Purchasable from an NPC:** price in gil, NPC name, and location (zone and map grid). A price
    can be a range, because the wiki shows how prices vary with fame, e.g. "240 - 278 gil". Any
    merchant notes are shown too, such as guild opening hours.
  - **Mob drop:** mob name, mob level, and zone. NMs are marked.
  - **Mission reward / Quest reward:** the mission or quest name, linked to its wiki page.
  - **Other:** any other source the wiki lists (e.g. battlefield rewards, chests, notes) is kept
    and shown as text, so nothing is silently dropped.
- Browse and search:
  - Find an item by name.
  - Browse by slot or weapon type, filtered by level range and job.
- An item with no known acquisition is still listed, marked "unknown source".
- Items listed as red links (the wiki has no page for them yet) are listed from the list tables
  only; their pages are never requested.
- **Out-of-era items** are labelled and **hidden by default**, with a toggle to show them. Each
  item's flag starts from the wiki and can be overridden by the user (see §5.0).
- Until an item's own page has been downloaded (see Data rules), its view shows the basic details
  from the slot/type list and says that acquisition and desynthesis details are still to come.
  Opening such an item asks for its page next, ahead of the background download.

**Data source (as observed 2026-12-15)**
- **Item lists:** `Category:Weapons` (2,099 pages) and `Category:Armor` (4,011 pages). The
  category listings are paginated 200 at a time, and robots.txt disallows the paging parameters
  (`?from=`, `?pagefrom=`). Instead, use the **tables at the top of each slot/type category page**,
  which list every item in that category on one page:
  - Weapon type pages (`Category:Swords`, `Category:Daggers`, …; 15 types): a table with columns
    Name / Level / Damage / Delay / DPS / Description / Jobs, e.g. 248 rows on `Category:Swords`.
    These pages also hold other tables (weapon skill caps, weapon skills); pick the table by its
    headers.
  - Armor slot pages (`Category:Head`, `Category:Body`, `Category:Rings`, …; 11 slots):
    `table.gear-table` with columns Name / Level / Slot / Jobs / Stats / Horizon Changes, e.g.
    500 rows on `Category:Head`.
  - `Category:Shields`: a table with columns Name / Level / Stats / Shield Type / Jobs /
    Horizon Changes (147 rows). The page also has a small reference table of shield sizes and block
    rates, which is ignored.
  - `Category:Throwing`: the weapon-style table, but **split into two tables** on the same page
    (34 + 35 rows).
  - **Rule:** recognise list tables by their column headers, not by CSS class or position, and read
    **every** matching table on a page.
  - **Known gap (found 2026-12-17):** the tables don't list every item in their category. For
    example `Category:Earrings` has 298 pages, but its table lists only about 237 items, two of
    which belong to other categories. Novia, Novio, Ethereal and Brutal Earring are among those
    missing. The page list under the table only shows 200 names, and robots.txt blocks the next
    page, so the app can't find the missing items itself.
  - About 26 list pages give the full item list with basic stats.
- **Item pages:** one per item, e.g. `/Bronze_Sword`, with these sections:
  - **Statistics:** the in-game description box. It holds the name, the slot or weapon type in
    brackets/parentheses (`[Neck]`, `(Sword)`), races, stats, `DMG:`/`Delay:` for weapons,
    `Lv. N`, and the job list. Weapons may also have extra lines (Damage Per Second, TP Per Hit).
  - **How to Obtain:** sub-sections, each its own type:
    - `Merchants`: `table.npc-table` with a price line and columns Name / Location / Type.
    - `Dropped From`: `table.droppedby` with columns Name / Level / Zone; NMs have "(NM)" after the name.
    - `Quest`, `Mission`: a list of names.
    - Free-text notes, e.g. "The Exclusive version… is a possible reward from BCNM30…".
  - **Synthesis Recipes:** present when the item is craftable; the recipes themselves are taken
    from Crafting Recipes rather than parsed again here.
  - **Desynthesis Recipes:** present when the item can be desynthesized.
  - Also present: Horizon Changes, Used in Recipes, and a line of the form
    "Auction House Category: Armor > Head".

**Data rules**
- The wiki's out-of-era default comes from the item page: a category beginning with "Upcoming"
  (e.g. "Upcoming: Patch 2.4") or "Out of Era", or the "Coming in Patch …" banner at the top of
  the page. Today `Category:Out_of_Era` holds only one page, while upcoming items such as the
  Mythic weapons are marked "Upcoming". The list tables don't carry this flag, so an item is shown
  until its page has been fetched; the download order means most such high-level items are checked
  late, so the label may appear only after the first pass reaches them.
- Weapons and armor are matched to recipes by result name, case-insensitive.
- The download has two stages:
  1. **Lists** (~26 pages, about 5 minutes): every item with name, slot or type, level, jobs and
     stats. The module is usable as soon as this finishes.
  2. **Item pages** (~6,100 pages, one request each): acquisition, desynthesis, races, full stats.
     Fetched in order of item level, lowest first; any item the user opens jumps to the front.
     At one request every 10 seconds, this first pass takes **about 17 hours**. It runs as a
     background job whenever HXIHelper is running. It is resumable, so closing the app and
     reopening it later continues where it left off, and each item becomes complete as soon as its
     page arrives.
- Later refreshes re-fetch the list pages and only the item pages whose sitemap date is newer
  than the copy already stored (§4 Change detection). Typically that is a small fraction of the
  first pass.
- **Adding a missing item** *(v0.2.3)*: the user pastes the item's wiki page address (e.g.
  `https://horizonffxi.wiki/Novia_Earring`) into the **Missing an item?** box on Weapons / Armor,
  or at the bottom of a character's gear search on the Profile tab.
  - The app downloads that one page through the usual queue and crawl delay (at the front of the
    queue), reads its Statistics box, and adds the item with its slot or weapon type, level,
    jobs, stats and how to obtain it. From a character's gear search, the item is also added to
    that character's gear.
  - Only addresses on horizonffxi.wiki are accepted, and only item pages. Category, File and
    Special pages, `/w/` addresses and addresses with query strings are refused; so is a page
    whose Statistics box shows no equipment slot. Plain page names also work.
  - An item the lists already have isn't downloaded again; the app just opens it.
  - The list of added pages is the user's own data and is kept in `user.db`. Every Update adds
    those items back after rebuilding the lists, unless a category table now lists them. Their
    pages are re-downloaded only when the wiki edits them, like any other item page.

### 5.3 Fishing

Moved out of Crafting Recipes into its own tab, because fishing works differently from synthesis.

**Requirements**
- A **Fishing** tab in the main navigation, alongside Crafting Recipes and Weapons / Armor.
- Lists every fish (and other catch) with its skill level, sorted by level by default, with a
  level-range filter.
- Search by fish name or by bait, e.g. "what can I catch with a Little Worm?".
- Also search by location and by rod.
- A fish's page shows its name, skill level, every location, every bait and every rod that works,
  plus a link to the fish on the wiki.
  - Rods that may break on that fish are marked, as the wiki marks them with "!!!".
  - Links to the Crafting Recipes that use the fish as an ingredient, e.g. in Cooking.
- Notes (§5.0) work on every Fishing page, keyed `fish:<name>` and `fish-list:...`.
  - Notes already written on fish pages while fish were Crafting recipes move to the new fish
    pages automatically the first time the updated app starts. If the new page already has a note,
    the old text is added below it, so nothing is lost. The fish data itself also moves across, so
    the tab isn't empty before the next Update.
- Crafting Recipes no longer lists fish, and its "ingredient used" search no longer finds bait.

**Data source**
- `Category:Fishing/All_Fish`: one table per skill band, with columns Name (Level) / Level /
  Location / Bait / Rods. Locations, bait and rods are bulleted lists. A rod that may break carries
  a red "!!!" marker.
- One page request, made during every Update, like the other list pages.

### 5.4 Jobs (v0.2.0)

**Requirements**
- A **Jobs** tab in the main navigation, listing every job available on HorizonXI, with a page for
  each job. *(v0.2.1)* The jobs are shown as **tiles in a grid**, each with the job's picture from
  the wiki's `Category:Jobs` page, its name and its three-letter abbreviation. The picture also
  appears next to the job's name on its page.
- A job's page has these sections:
  - **Job abilities:** every ability with the level it's learned and an explanation of what it does.
  - **Job traits:** every trait (and each tier, e.g. Resist Virus II) with its level and an
    explanation.
  - **Spells**, for jobs that cast them (white and black magic, songs, ninjutsu, summoning, blue
    magic): every spell with the level **this job** can use it and an explanation, plus its MP
    cost, casting time, element and magic type (e.g. Healing Magic). A spell shared by several jobs
    shows each job's own level on that job's page.
  - **Weapons:** every weapon type the job can use. *(v0.2.1)* Each weapon type is its own
    collapsible panel, **collapsed by default**, and the panels are ordered by the job's skill rank,
    best first: A+, A, A-, B+, B, B-, C+, C, C-, D, E, F, G. The panel heading shows the weapon type,
    rank, caps at 37 and 75, and the number of weapon skills. Each panel has:
    - a link to **Weapons / Armor already filtered to that weapon type and this job**, sorted by
      level (e.g. Warrior → Great Axe opens `/equipment?cat=Great_Axes&job=WAR`);
    - the job's **skill rank** in that weapon type (e.g. "Great Axe A-");
    - the **weapon skills** for that weapon type, each with its requirements (e.g. "30 skill
      level", or a quest), an explanation, its skillchain properties, and its stat modifiers
      (e.g. STR 20%, INT 20%).
  - **Magic skills:** the job's rank in each magic skill it has (e.g. "Healing Magic A+"), shown
    the same way. *(v0.2.2)* The Skill Ranks panel lists only the magic and defensive skills;
    weapon ranks are in the Weapons panel. The skill-cap table below still covers every skill.
  - **Skill caps:** a table of the job's skill cap at every level from 1 to 75, one column per
    weapon, defensive and magic skill it has, so you can see what a skill caps at for any level.
    It is collapsed by default, and the current skill rank is shown in each column heading.
  - **Merits:** every job-specific merit, in Group 1 and Group 2, each with its description and
    the merit points it costs.
    - Group 1: 1, 2, 3, 4 and 5 points for the 1st to 5th upgrade (15 for all five).
    - Group 2: 3, 4, 5, 5 and 5 points (22 for all five).
    - Each merit can be upgraded at most 5 times, and each group allows at most 10 upgrades per
      job.
  - **Pet commands**, for the pet jobs:
    - **Summoner:** every Blood Pact (Rage, Ward and Astral Flow), with the level, avatar, MP cost,
      element and effect. They can be grouped or filtered by avatar.
    - **Beastmaster:** the pet commands (Fight, Heel, Sic, Ready, Reward, …), each with its level
      and explanation, and every familiar (jug pet), with the jug item, its Ready moves (with
      charges), the level it becomes available, and its level cap and duration.
    - **Puppetmaster:** the automaton commands (Activate, Deploy, Retrieve, …) with level and
      explanation, and the elemental Maneuvers with their level, element and associated stat.
- Abilities, traits, spells, merits and pet commands are listed in level order, and their tables
  can be sorted (§5.0).
- Notes (§5.0) work on the Jobs tab and on every job page, keyed `job-list:all` and `job:<ABBR>`.

**Data source (as observed 2026-12-16)**
- **Job pages** (`/Warrior`, `/White_Mage`, …): 18 jobs have pages. Dancer and Scholar don't
  exist on the HorizonXI wiki (404), so they are not shown. The page tables include:
  - **Job Abilities:** columns Level / Name.
  - **Job Traits:** columns Level / Trait.
  - **Skills:** columns Skill / Rank / 37 / 75, split into weapon skills (Hand-to-Hand … Throwing),
    defensive skills (Evasion, Shield, …) and magic skills.
  - **Skill caps:** a collapsed table with columns Level / one per skill, with a row for every
    level 1–75.
  - **Group 1 Merits / Group 2 Merits:** columns Name / Description.
  - Also job-specific equipment, which is not used here.
- **Ability pages** (e.g. `/Berserk`): a "Job Ability" box with the description, job, level,
  recast and duration, followed by Notes and Horizon Changes.
- **Trait pages** (e.g. `/Double_Attack`): "Description: …", then a table of the jobs that learn
  each tier and at what level.
- **Spells:** no single per-job list exists. The spells are the members of the magic categories,
  each under 200 pages, so they can be listed without paging: `Category:White_Magic` (117),
  `Category:Black_Magic` (108), `Category:Songs` (86), `Category:Ninjutsu` (42),
  `Category:Summoning_Magic` (99) and `Category:Blue_Magic` (121). Each spell's page has a
  `table.infobox-magic` with the description, MP cost, element, casting and recast time, and
  **Jobs** with each job's level (e.g. "White Mage Lv. 1, Red Mage Lv. 3, Paladin Lv. 5").
- **Merit costs:** `Category:Merit_Points` states the costs in text: Group 1 "[1>2>3>4>5]",
  Group 2 "[3>4>5>5>5]", "Maximum per item: 5", "Max combo: 10 (for each job)".
- **Pet commands:**
  - `/Blood_Pact`: tables for Astral Flow, Rage and Ward with columns Lv. / Blood Pact / Avatar /
    MP / Element / Effect (Rage also has damage type and skillchain).
  - `Category:Familiars` (reached from `/Jug_Pet`): one table with columns Familiar / Family /
    Ready Moves / Type / Job Level Available / Base Level / Cap / Time.
  - `Category:Pet_Commands`: 27 pages (fewer than 200, so no paging), each with a "Pet Command" box
    giving the description, job and level.
  - `/Maneuvers`: a table with columns Level / Maneuver / Element / Associated Stat. `/Automaton`
    has a Pet Commands table with columns Level / Command / Effect.
- **Weapon skills:** the weapon-type category pages that Weapons / Armor already downloads
  (`Category:Swords`, …) each have a table with columns Name / Requirements /
  Description/Skillchain Properties/Modifiers / Horizon Changes. These are parsed from the same
  download, so they cost no extra requests. The weapon skills are stored by Weapons / Armor and
  offered to Jobs through its lookup API, keeping to the module contract.

- **Job pictures** *(v0.2.1)*: `Category:Jobs` shows each job as a linked picture followed by its
  name. The pictures are under `/w/images/`, which robots.txt allows. The largest size the page
  offers is used.

**Data rules**
- Job pictures are downloaded through the same queue and crawl delay as pages, once per job, and
  again only if the wiki changes which picture it shows (18 requests, about 3 minutes, the first
  time). `Category:Jobs` itself is a list page, re-read on every Update. Until a picture has
  arrived, the tile shows the job's abbreviation instead.
- An ability, trait or spell is downloaded once and shared by every job that uses it.
- All 18 jobs with wiki pages are available on HorizonXI, including Blue Mage, Corsair and
  Puppetmaster, and are shown as normal jobs. Some wiki pages still call Treasures of Aht Urhgan
  content "planned" or "not in yet" (e.g. the Automaton page); those notes are out of date and are
  ignored. Jobs have no out-of-era flag.
- **Download size:** the 18 job pages and 6 magic category listings are list pages, re-fetched on
  every Update (24 requests, about 4 minutes). On top of that come about 200 ability pages, 56
  trait pages and about 570 spell pages: roughly **830 pages, about 2.5 hours the first time** at
  the 10-second crawl delay. Like item details, they download in the background after the lists,
  resume after a restart, and later Updates only fetch pages edited since. Opening a job page
  moves that job's missing pages to the front of the queue.
- Pet commands and merit costs add about 33 more pages (Blood Pact, Familiars, Maneuvers,
  Automaton, merit points and the 27 pet-command pages), about 6 more minutes the first time.
- Merit costs come from the group (1 or 2), not from each merit's own page, so merits need no
  extra requests beyond the job pages.
- This module adds new pages to download; it doesn't need anything new from the weapon and armor
  item pages already downloaded, so those are not downloaded again (see §8).

### 5.5 Profile (v0.2.2)

**What the user can do**
- A **Profile** tab, empty at first, where the user creates **characters** by name (up to 40
  characters). Each character is shown as a tile; clicking it opens that character's profile.
  Characters can be renamed or deleted (deleting asks first and removes everything below).
- **Race and sex** *(v0.3.1)*: chosen when a character is created, from the combinations the game
  has: Hume, Elvaan or Tarutaru (male or female), Mithra (female only) and Galka (male only). It's
  shown on the character's tile and in a list in the character's header, which saves as soon as
  it's changed. Characters made before v0.3.1 show "Race not set" until the user picks one.
  - *(v0.3.4)* Each tile shows a **race badge** for the character's race and sex, in place of
    the picture of its highest job: a shield in the race's colour (Hume blue, Elvaan green,
    Tarutaru orange, Mithra purple, Galka red-brown) with the race's initial and a ♂ or ♀ mark.
    A character with no race set shows a grey "?" shield. The badges are original drawings
    (not the game's art), 120 × 120 SVGs in `web/static/races/` named `<Race>-<Sex>.svg` and
    `unknown.svg`.
  - *(v0.3.4)* Under the race, the tile's job line gives the number of jobs, then how many are
    at level 75 ("6 jobs · 3 at 75"). With none at 75 it names the highest job and its level
    instead ("6 jobs · highest WAR 37"). With every job at level 1 it gives the number of jobs
    alone.
- **Jobs:** a new character starts with the six beginner jobs (WAR, MNK, WHM, BLM, RDM, THF) at
  level 1. Any other job can be added with its level, and any job can be removed (with its job
  merits and gearsets, after asking). Valid levels are **1–75**.
- **Reached 75:** each job remembers whether it has ever reached 75. Setting a job to 75 marks it,
  and the mark stays if the level later drops; the user can also tick it for a job that got there
  before.
- **Merits:**
  - **General merits** from the wiki's Category:Merit_Points page: HP/MP, Attributes, Weapon
    Skills, Defensive Skills, Magic Skills and Other. Each category shows its point costs, the
    limit per merit and the limit for the category (e.g. HP/MP: 8 upgrades in total).
  - **Job merits** (Group 1 and Group 2, from the job pages) for each of the character's jobs.
    They **open only once that job has reached 75**; until then they're shown locked.
  - Merits are raised and lowered with − / + buttons. The app enforces the per-merit and
    per-category (or per-group) limits, and shows the points spent on each merit and in total.
- **Gear:** the armor and weapons a character owns, with a **quantity** for each (e.g. two of the
  same ring).
  - *(v0.2.4)* The Gear panel has **one tab per item slot** (Main, Sub, Ranged, Ammo, Head, Neck,
    Ear, Body, Hands, Ring, Back, Waist, Legs, Feet), each showing how many pieces the character
    has. A tab lists that slot's gear, with quantities, and has a search to add gear for that
    slot (plus the box for adding an item from its wiki page). *(v0.3.3)* Each tab lists its gear
    in alphabetical order. It opens on the first slot with gear. The open tab is kept in the page address, so it stays open after a change. The arrow
    keys move between tabs. Gear no longer in the item lists gets its own tab.
  - Every item page in Weapons / Armor has an **I have this** box: pick a character and how
    many; 0 removes it. The box also says which characters own the item.
- **Gearsets:** named sets for one of the character's jobs. The set shows the 16 equipment slots
  (Main, Sub, Ranged, Ammo, Head, Neck, Ear 1, Ear 2, Body, Hands, Ring 1, Ring 2, Back, Waist,
  Legs, Feet); clicking a slot lists the character's owned gear for it, with a search box.
  *(v0.3.3)* The list is in alphabetical order.
  - *(v0.4.6)* **Dual Wield:** a one-handed weapon (dagger, sword, axe, club, katana) can go in
    Sub when the gearset's job has Dual Wield: Ninja from level 10, or any other job with Ninja as
    its support job. A support job's level is half the main job's, capped at the character's own
    Ninja level, so this needs Ninja 10+ on the profile and the gearset's job at 20+. Sub's list
    then includes one-handed weapons (with a note saying why); the suggestions and Gear targets list
    them for Sub too, counting their stats but not their damage. A weapon in Sub without Dual
    Wield is flagged on the slot, as is a two-handed one.
  - *(v0.3.3)* **Compare:** clicking a slot also shows, under the slot grid, the piece in that slot
    now (name, level, weapon DMG and Delay, and its stats from the wiki), or says the slot is
    empty. Pointing at a piece in the list (or moving to it with the keyboard) shows that piece
    the same way underneath, with what swapping it in would change: one chip per stat, gains
    green and losses red (less damage taken counts as a gain). The last piece pointed at stays
    shown. Close hides the list and the comparison.
  - *(v0.3.3)* The **Pieces** table that used to be at the bottom of the gearset page is gone; the
    slot grid, Total stats and Compare show the same.
  - **Usable items only:** the list shows owned items for that slot that the job can equip, at or
    below the job's current level. Items whose jobs the wiki doesn't list are included and
    flagged. A **Show everything I own for this slot** toggle lists all owned items for the slot.
  - With a two-handed weapon in Main, nothing is offered for Sub. Ninja from level 10 (Dual
    Wield) is also offered one-handed weapons for Sub.
  - An item can't fill more slots than the character has of it (e.g. one ring can't go in both
    ring slots).
  - *(v0.2.6)* **Total stats**, at the top right of the gearset page: the sum of every stat the
    equipped pieces give, with **gains in green and losses in red** (e.g. HP −15 in red,
    Evasion +10 in green). DEF comes first, then HP, MP, the attributes, accuracy and attack,
    and the rest. A stat that adds up to 0 is left out. A piece in two slots (one ring in each
    ring slot) counts twice.
    - Stats are read from each item's stat text on the wiki: DEF and every "Name +N" or
      "Name −N%". Weapon DMG and Delay belong to the weapon and aren't added in; the page says
      so.
    - Bonuses that only apply in some situations aren't added in. They're listed under the
      totals in a collapsed "Only in some situations" list. These are ones that follow a
      condition such as "Automaton:", "Vs. Birds:", "In areas under own nation's control:",
      "Set:", "Enchantment:", "Latent effect:" or "Assault:".
    - Notes the wiki puts in the stat text are skipped: "Cannot Equip Headgear", the
      "HorizonXI specific changes" marker, descriptions like "Enhances … spells". Where it gives
      HorizonXI's value and then retail's ("Accuracy +8 Accuracy +5 in Retail"), only
      HorizonXI's counts.
  - *(v0.3.0)* **Suggest gear**, on the gearset page: a place for buttons that suggest a set. The
    first is **Weapon skill…**:
    1. Pick a **weapon**, from the gearset's job's weapon types (best skill rank first), then one
       of that weapon's **weapon skills**. Each weapon skill shows its description, modifiers and
       skillchain. It also notes anything that may stop the character using it yet: a skill level
       above the job's skill cap at its current level, a different main or support job needed, a
       quest, or a specific weapon (relic and mythic weapon skills). Any of them can still be
       picked.
    2. **Suggest gear** looks at the character's **own gear only**, usable by the job at its
       current level, and suggests a piece for each slot. Pieces are compared by what they add to
       that weapon skill:
       - its modifiers at their percentage (STR 30% → each STR counts 0.3);
       - for physical skills, Attack ×0.12 and Accuracy ×0.08 (Ranged Attack / Ranged Accuracy
         for archery, marksmanship and throwing);
       - for elemental skills (the description says "elemental"), Magic Attack Bonus ×1 and Magic
         Accuracy ×0.1;
       - the weapon's DMG ×1 (×0.5 for elemental skills).
       The page shows these weights and says it's a rule of thumb for sorting the user's gear, not
       a damage calculation.
    3. The **preview** lists every slot with the suggested piece, what it adds, and what's in the
       set now. Where several owned pieces could work, a list lets the user choose; it also offers
       "Keep <current piece>" and "Leave empty". Slots where nothing owned helps say so. Changed
       slots are marked.
       - The weapon goes in Main (Ranged for ranged weapon skills); for a relic or mythic weapon
         skill, only the named weapon.
       - With a two-handed weapon, Sub stays empty.
       - Two ears and two rings never use more copies than the character owns.
    4. **Use this gear** saves the chosen pieces into the gearset in one step. Slots set to
       "Keep" stay as they are, and if any piece can't go in its slot, nothing is saved.
  - *(v0.3.2)* **Evasion**, the second Suggest gear button: an evasion set from the character's own
    gear, usable by the job at its current level, with the same preview, per-slot choice and
    **Use this gear**. Pieces are compared by Evasion ×1, Evasion skill ×1 and AGI ×0.5 (each AGI
    gives about half a point of evasion). Main, Sub and Ranged default to **Keep**, because
    changing them in the game resets TP; the pieces that would help are still listed for the user
    to choose. With a two-handed weapon in Main, Sub stays empty.
  - *(v0.3.3)* **Haste** and **PDT**, two more buttons that work like Evasion (same preview, and
    Main, Sub and Ranged kept by default):
    - Haste: gear Haste, each 1% counts 1.
    - PDT (physical damage taken): each 1% of "Physical damage taken −N%" or "Damage taken −N%"
      counts 1, and DEF ×0.05 (40 DEF counts as much as 2%), mostly to choose between pieces
      without PDT. Magic and breath damage taken don't count.
    - Haste or damage taken that applies only in some situations (latent effects, sets, pets)
      doesn't count, as in Total stats.
  - *(v0.4.6)* **Weapons in the dropdowns:** in every suggestion and in Gear targets, Main, Sub
    and Ranged list every usable weapon (owned, for the suggestions), even those that add nothing
    to the score, best score first: a weapon is often chosen for what the score doesn't see (an
    added effect, double attacks, a latent effect). Other slots still list only what helps (up to
    8 in a suggestion). Gear targets says how many of those listed add to the score.
  - *(v0.4.6)* **Ranged attack** and **Ranged INT attack**, two more set kinds in both windows below
    (preview and Keep defaults as for Evasion):
    - Ranged attack: Ranged Attack ×1, STR ×1 (STR adds to ranged attack one for one), Ranged
      Accuracy ×0.5, AGI ×0.375 (about 0.75 ranged accuracy per AGI, at half), and the DMG of the
      ranged weapon and ammo ×1.
    - Ranged INT attack, for bolts and arrows whose added effect is magic damage: INT ×1, Magic
      Attack Bonus ×1, Magic Accuracy ×0.25, Ranged Accuracy ×0.25 and AGI ×0.2 (the shot still has
      to land); weapon and ammo DMG don't count.
  - *(v0.4.5)* The **Suggest gear** panel has two buttons, each opening a window:
    - **Suggest available gear**: Weapon skill…, Evasion, Haste and PDT, which work as above
      (choosing one closes the window and shows the suggestion in the panel).
    - **Gear targets**: the best gear in the game for a use, whether the character owns it or not,
      to know what to go after. The uses match **Suggest available gear**: **Weapon skill…**,
      **Evasion**, **Haste**, **PDT**, **Ranged attack** and **Ranged INT attack**, each scored as its
      suggestion is. Weapon skill… first asks
      for a weapon and one of its weapon skills (with the same notes on requirements); the weapon slot
      (Main, or Ranged for a ranged weapon skill; Ranged and Ammo for throwing) then lists only
      weapons of that type, counting their damage (only the named weapon for a relic or mythic
      skill), other hands get no weapons, Main is skipped for a ranged weapon skill, and Sub only
      takes grips with a two-handed weapon.
      After choosing a use, pick an item slot (Main … Feet; one Ear and one Ring); the window lists the
      gear for that slot the gearset's job can equip at the character's level, best score first
      (up to 30, and how many help in all), out-of-era gear left out. Each row has the item (linked
      to its Weapons / Armor page, marked *owned* or *in this set*), its level, score, the stats
      that count, all its stats, and a link to its page on the HorizonXI wiki.
  - Problems are flagged on the slot instead of blocking: an item the job can't equip, one above
    the job's level, gear the character no longer owns.
- Private notes work on the Profile tab, each character and each gearset.

**Layout** *(v0.2.5, from the design mockup "HXIHelper profile page: compact layouts")*
- A header card with the name, Rename and Delete, and summary chips: highest job, jobs at 75,
  number of jobs, merit points spent, pieces of gear, gearsets.
- Two columns, which stack on a narrow window: **Jobs** and **Merits** on the left, **Gear** and
  **Gearsets** on the right.
- **Jobs:** a grid of all 18 jobs in game order. Each tile shows the abbreviation and the level;
  gold means the job has reached 75, and a dashed tile with "+" is a job the character doesn't
  have. Clicking a tile opens one editor row under the grid: level, "has reached 75", a link to
  the job's page, and Remove job (or Add this job).
- **Merits:** one line per general category and per unlocked job group (e.g. "WAR · Group 1").
  Each line has a fill meter, "used / maximum" and the points spent. Clicking a line opens its
  − / + controls, one line at a time. Locked jobs are listed in a single line at the end.
- **Gear:** the slot tabs as a compact grid with counts. Each item is one line: name, jobs,
  level, quantity and a ✕ to remove it. *(v0.4.5)* The slot's list scrolls in its own pane
  (about eight rows show), so the panel stays short. A search box adds gear; results only appear once you
  type. **Paste wiki link** opens the box for adding a missing item.
- **Gearsets:** **New gearset** opens a small form (job and name). *(v0.4.5)* Gearsets are grouped
  by job in collapsible panels, in job order; each panel's heading shows the job, the character's
  level in it and how many gearsets it has. Inside, each gearset is one line (A–Z): its name, its
  first three pieces, and a 16-segment bar showing how many slots are filled. A character with
  gearsets for one job only sees that panel open. Which panels are open is remembered for each
  character in the browser, and coming back from a gearset opens that gearset's job.
- The selected job and the open merit line survive the reload after a change. They're
  remembered for the browser tab only. The open gear tab stays in the page address.

**Data rules**
- All of this is the user's own data and lives in `user.db`; an Update never changes it.
- Items are referred to by the same key as Weapons / Armor uses (the lower-cased name). If an
  item disappears from the wiki's lists, a character keeps it and it's listed as "no longer in
  the item lists".
- The general merit list is read from Category:Merit_Points, which is already downloaded on every
  Update, so it costs no extra requests.
- Removing gear from a character leaves it in gearsets, flagged as no longer owned.

### 5.6 Areas (v0.4.0)

The first step towards bringing game information together in one place: the world's regions and
their zones, from the HorizonXI wiki.

**Data source**
- **`Category:Areas`** (downloaded with each Update from the wiki, one page): the zone lists under its
  "The Middle Lands", "The Aradjiah Continent" and "Other Areas" headings. Each `<h3>` heading is a
  group (a region such as Ronfaure, a nation such as "The Republic of Bastok", or another group
  such as Promyvion or Airships), and the zone links below it, up to the next heading, are its zones.
  - Blocks the wiki hides on HorizonXI (classes `wotg` and `soa`: Shadowreign and Adoulin) are
    skipped; the Aht Urhgan block (`toau`) is shown on the wiki, so it's included.
  - Kinds: under "Other Areas" → other; a heading starting "The " or ending "Cities" → nation or
    cities; anything else → region.
  - A region's own page is its category (`Category:Ronfaure`), from the page's subcategory list;
    otherwise the page the heading links to.
  - A zone can be listed in more than one group (Kazham under Outland Cities and Elshimo Lowlands).
- **Each zone's page** (in the background after an Update, like item and job details; about 200
  pages): the description, the **Connections** box (each connected zone with the map grid squares
  where it's reached), and the **Zone Information** table: type (Outdoor, Dungeon, City,
  Battlefield…), maps, map acquisition, miscellaneous (mounts, tractor…), hobbies (fishing, logging,
  digging…), weather, region, expansion, requirements, restrictions, background music and notes.
  - **Maps**: one thumbnail per map in the Maps row; the full-size image's address is worked out
    from the thumbnail's (`/w/images/thumb/e/ec/X.png/20px-X.png` → `/w/images/e/ec/X.png`). "No Map"
    means none.
- **Each region's page** (in the background, after the zones): its description and its
  **Outpost** section ("The outpost of this region is located in West Ronfaure at G-9."): the zone
  and the grid square. Regions without that section have no outpost.
- Zone and region pages are downloaded again only when the sitemap says they changed. Opening a
  zone that isn't downloaded yet fetches it next (ahead of the background download).
- Tables in `wiki.db`: `area_groups`, `area_group_zones`, `area_details` (one row per zone or region
  page). They're included in Export wiki data, so HXIHelper Resources carries them.

**Pages**
- **Areas** (`/areas`): the sections in the wiki's order, each with its groups as cards (nations and
  cities, then regions, then other areas), each card listing its zones with their type and the
  region's outpost. A **Find a zone or region** box filters as you type.
- **A region** (`/areas/region/<name>`): its description, its outpost (zone and grid square), and
  a table of its zones (type, number of maps; the outpost zone marked).
- **A zone** (`/areas/zone/<page title>`): type, expansion and outpost badges; the description;
  **Connections** (a link to each connected zone in the app, or to the wiki for zones not in the
  lists, with the grid squares), plus "Also reached from" for zones that connect here but aren't in
  this zone's own list; **Zone information**; and **Maps**, shown at up to 380 px, each opening
  full size in a new tab. Maps are shown from the wiki when the page is opened (not stored in
  HXIHelper), so they need an internet connection. Zones without maps say so.
- Notes can be kept on the Areas page, each region and each zone, like other pages.
- *(v0.4.1)* **Maps**, **Mobs** and **Fishing** are collapsible panels on the zone page, closed at
  first (so maps load from the wiki only when the panel is opened). Each panel's heading says what's
  inside (number of maps, monsters by kind, catches).
  - **Mobs**: the zone's notorious monsters, monsters and event monsters, each as a table: name (a
    link to the mob's page) with any condition ("During foggy weather"), level, drops, steal,
    family, spawns (a count, or a link to the NM's spawn-location map) and notes. The wiki's note
    codes (A, NA, L, S, H, M…) explain themselves when pointed at.
  - **Fishing**: each catch with its skill cap and body of water. Fish link to their page on the
    Fishing tab; anything else links like a drop (below).
  - **Drop, steal and catch links**: to HXIHelper's own page when it has one (Weapons / Armor first,
    then Fishing), otherwise to the item's page on the wiki (marked ↗).
- *(v0.4.1)* The zone parser reads two more parts of each zone page:
  - the tables under "Notorious Monsters Found Here", "Regular Monsters Found Here" and "Event
    Monsters Found Here" (columns by heading: Name, Level, Drops, Steal, Family, Spawns, Notes);
  - the `fishing-table` (Fish, Cap, Body of Water, with the body of water spanning rows).
  - Zone pages saved by v0.4.0 lack these, so each is downloaded once more (marked by the saved
    data's parser version, `v`); opening such a zone fetches it first.

### 5.7 Mobs (v0.4.1)

- Built from the monster tables of the zone pages (§5.6), kept in `area_mobs` in `wiki.db`: one
  row per monster per zone. A mob that lives in several zones (by name) has one **instance** per
  zone, each with that zone's level, drops, steal, family, spawns and notes.
- **Mobs tab** (`/mobs`): every mob once, with its levels, zones and family; NM and event badges. A
  search box filters by mob, zone or family, and a checkbox shows notorious monsters only. Sorting
  by level uses each mob's lowest level.
- **A mob** (`/mobs/<name>`): one card per instance (its zone, linked), with level, drops, steal,
  family, spawns and notes; drops and steal link as on the zone page.
- **Drop rates (v0.4.3)** come from [LandSandBoat](https://github.com/LandSandBoat/server), the
  open-source server HorizonXI is built on. After **Update from the wiki**, a background job
  (`lsb-drops`) reads the latest commit of its `base` branch; if it is the one already stored, it
  stops. Otherwise it downloads `sql/item_basic.sql` (item names) and `sql/zone_settings.sql` (zone
  folders), lists `data/zones/` with the GitHub API, and downloads `mobs.yaml` only for the wiki's
  zones whose file changed (the first time about 200 files, ~60 MB; only each file's `templates:`
  block is read and kept). Requests are one at a time.
  - **Matching:** a zone by its name with case, spaces and punctuation ignored; a mob by the
    template's `display_name`, then its name, then its name without a `_[…]` or lower-case job tag
    (`Bomb_blm` → Bomb), best match first; an item by LandSandBoat's short or long name
    (`pinch_of_bomb_ash` → Bomb Ash). Variants matched equally (e.g. `Bomb_blm` and `Bomb_war`
    without display names) give the higher rate, marked as varying.
  - **Rate shown:** a roll's `chance` is a name (always 100%, very common 24%, common 15%, uncommon
    10%, rare 5%, very rare 1%, super rare 0.5%, ultra rare 0.1%) or a number, which is a percentage.
    A `one_of` roll gives one of its members: evenly for a list, by the given percentages for a map;
    `nothing` takes its share but isn't listed. An item's rate is the roll's chance times its share;
    hovering the rate says how it was worked out.
  - **Treasure Hunter (v0.4.4):** the zone page's Mobs panel, the mob page and the item page's
    *Dropped by* table have a **Treasure Hunter** selector (TH0–TH4: HorizonXI's Treasure Hunter goes
    no higher, though LandSandBoat's table runs to TH14). Every rate on the page shows
    the chance at that level, worked out as LandSandBoat does (`scripts/combat/basic/treasure_hunter.lua`):
    the roll's base chance falls in a bracket (very common … ultra rare) and the level picks the
    chance from its table; a 100% roll is unaffected. Even at TH0 a chance between the named ones
    is used as its bracket's (6% → 5%). The choice is remembered in the browser and applies on every
    page; rates shown at TH1 or above are highlighted. The item page's column sorts by the shown rate.
  - v0.4.4 corrects v0.4.3, which read a numeric chance as out of 1000 and skipped `one_of` maps; its
    tables are replaced, so the next **Update from the wiki** reads every zone file again.
  - Mobs LandSandBoat doesn't have (HorizonXI's own) and items it doesn't list for a mob get no
    rate. Rates appear beside each drop on the zone and mob pages, and in a **Drop rate** column of
    an item's *Dropped by* table (a dash when there is none). Every page's footer credits
    LandSandBoat with a link. The tables are in `wiki.db`, so they travel with the export to
    HXIHelper Resources.


### 5.8 Items (v0.4.2)

- Built from what the other tabs already have; the Items tab downloads nothing itself. An item is
  any name that appears as a recipe's result or ingredient (Crafting Recipes), a mob's drop or
  steal (Mobs, from the zone pages), or a catch in a zone's fishing list (Areas). Items are matched
  by name, ignoring case and extra spaces.
- **Items tab** (`/items`): every item A–Z, 200 to a page, with counts of mobs that drop it, mobs to
  steal it from, fishing zones, recipes making it and recipes using it. A search box, and a filter
  by source (dropped, stolen, caught, crafted, used in recipes).
- **An item** (`/items/<name>`): links to its page in Weapons / Armor or on the Fishing tab when
  HXIHelper has one, and to the wiki; then **Dropped by** and **Stolen from** (mob, zone, level,
  NM badge, condition), **Caught fishing** (zone, body of water, cap; the zone link opens its Fishing
  panel), **Crafted by** and **Used in** (recipe, craft, level, ingredients).
- **Links to item pages**: mob drops and steals (zone pages and mob pages), catches in a zone's
  Fishing panel that aren't fish (fish still open the Fishing tab), and a recipe's result (its
  heading) and ingredients. An ingredient's "⚒ how to make" chip stays.

## 6. Non-functional requirements

- **Respecting the wiki:** downloading is deliberately slow, so HXIHelper never causes problems
  for horizonffxi.wiki.
  - Read the wiki's `robots.txt` before each refresh and obey it: no disallowed paths, and wait at
    least the stated `Crawl-delay` between requests. Today that is 10 seconds.
  - One request at a time, never in parallel. Queue order: what the user is looking at, then list
    pages during an Update, then the background item-page download.
  - On 429 or 5xx responses, back off (doubling the wait each time) and pause the job after
    repeated failures rather than retrying forever.
  - Only rendered article and category pages, plus the sitemaps. No API, `action=`, `Special:`, or
    paging URLs, all of which robots.txt disallows.
  - Use a User-Agent that names HXIHelper.
  - Each friend's install downloads separately, so these limits matter more, not less, once the
    app is shared.
- Searches return in well under a second on a full database.
- The local server uses little memory and CPU while idle, since it may stay running alongside the game.
- Automated tests for parsers, using saved HTML fixtures, so wiki layout changes are caught early.

## 7. Decisions log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-14 | Scrape the rendered All_Recipes pages rather than individual item pages | ~25 requests instead of thousands; the wiki blocks the raw/API endpoints for bots |
| 2026-12-15 | HorizonCraftDB prototype retired; work continues as HXIHelper, a general multi-module app | Broader goal than a recipe browser |
| 2026-12-15 | Delivered as an installer; UI is a browser talking to a local web server (replaces PyQt6) | User requirement |
| 2026-12-15 | Audience: mainly the author, possibly shared with a few friends; not distributed publicly | Sets the bar for installer and first-run polish |
| 2026-12-15 | Modules are added one at a time; Crafting Recipes confirmed, Weapons / Armor added next | User direction |
| 2026-12-15 | Weapons / Armor shows jobs and races, has name search and slot/type browsing, and links to Crafting Recipes | Confirmed by user |
| 2026-12-15 | Weapons / Armor includes desynthesis results | User request |
| 2026-12-15 | Download slowly: obey robots.txt, including its 10-second crawl delay, one request at a time. Replaces the prototype's 3 concurrent requests | User priority: never cause issues for the wiki |
| 2026-12-15 | Re-fetch a page only if its sitemap `lastmod` is newer than the stored copy; always re-fetch list pages | Minimises requests. The sitemaps are rewritten daily and cover every page; the `Last-Modified` header reflects cache time, not edits |
| 2026-12-15 | Item lists come from the tables on slot/type category pages, not category paging | Category paging is disallowed by robots.txt |
| 2026-12-15 | Not-yet-available (out-of-era / upcoming) items are labelled and hidden by default, with a toggle | User choice |
| 2026-12-15 | Out-of-era flag defaults from the wiki (off unless marked) and the user can override it per item | User request: user decides what counts as out of era |
| 2026-12-15 | Private notes on any page, stored locally and keyed to the page's content | User request |
| 2026-12-15 | Separate databases for wiki reference data and user data | Refreshes can rebuild wiki data without risking notes or overrides |
| 2026-12-15 | Repository: public GitHub repo `cgsteib/HXIHelper`; push only on the owner's go-ahead | Public so friends can download releases and get update notices |
| 2026-12-15 | Local use only: the server listens on 127.0.0.1 and is never exposed to the network | User choice |
| 2026-12-15 | Python + asyncio, aiohttp (server and client), SQLite, server-rendered pages with light JavaScript | Simple, one async stack, easy to change |
| 2026-12-15 | Code on GitHub; GitHub Actions builds the installer; the app checks GitHub Releases for new versions and notifies, never auto-installs | User has a GitHub account; easy updates for friends |
| 2026-12-15 | Item pages fetched lowest level first, opened items jump the queue; refresh only on demand; show Horizon Changes | Confirmed defaults |
| 2026-12-15 | Per-user install without admin rights; data in `%LOCALAPPDATA%\HXIHelper`; tray icon with Open/Quit; uninstaller keeps data unless asked | Confirmed defaults |
| 2026-12-16 | v0.1.0 built: PyInstaller one-folder build packed by Inno Setup (per-user, `%LOCALAPPDATA%\Programs\HXIHelper`); default port 8642 | Implementation choices |
| 2026-12-16 | Jobs from later expansions that the wiki hides on HorizonXI pages (e.g. RUN, in `soa` spans) are left out of job lists | Matches what the wiki shows |
| 2026-12-16 | Every table sortable by any column, clicking again reverses the direction | User feedback |
| 2026-12-16 | Fishing moves out of Crafting Recipes into its own module and tab | User feedback |
| 2026-12-16 | Confirmed extras: sort kept in the page address; fish search by location and rod; rods that may break marked; fish pages link to recipes that use the fish | Confirmed by user |
| 2026-12-16 | Sorting, the Fishing module and the confirmed extras built; still version 0.1.0 | User direction |
| 2026-12-16 | Jobs module specified for v0.2.0; version 0.2.0 approved by the owner | User request |
| 2026-12-16 | Blue Mage, Corsair and Puppetmaster are available on HorizonXI; outdated wiki notes saying otherwise are ignored, and jobs have no out-of-era flag | Owner confirmed |
| 2026-12-16 | Jobs: skill ranks and the full skill-cap table for weapon, defensive and magic skills; spell MP cost, casting time, element and magic type; merits with description and point costs; pet commands for Summoner, Beastmaster and Puppetmaster. No wiki links; support-job view deferred | Owner's choices |
| 2026-12-16 | Version stays 0.1.0. The version number only changes when the owner approves it; ask before every change | User direction |
| 2026-12-24 | v0.4.6: Main, Sub and Ranged dropdowns in the suggestions and Gear targets list every usable weapon, even if it adds nothing to the score; Ranged attack and Ranged INT attack (magic bolts and arrows) in Suggest available gear and Gear targets; one-handed weapons in Sub with Dual Wield from Ninja, as main job (10+) or support job (profile's NIN 10+, gearset job 20+) | Owner request. Support job level taken as half the main job's, capped by the profile's NIN level; the support job's unlock quest isn't tracked |
| 2026-12-23 | v0.4.5: the profile page groups gearsets in a collapsible panel per job; the gearset page's Suggest gear panel opens two windows: Suggest available gear (the existing buttons) and Gear targets (best gear per slot for a weapon skill, evasion, haste or PDT, owned or not, with wiki links); the profile's Gear panel scrolls the chosen slot's list | Owner request |
| 2026-12-20 | v0.4.4: Treasure Hunter selector (TH0–TH4, HorizonXI's limit) for drop rates on zone, mob and item pages, using LandSandBoat's TH table; numeric chances and one_of shares read correctly | Owner request. Rates are worked out in the page from each roll's base chance, so no extra data is needed; the fix replaces v0.4.3's tables, so zone files are read again once |
| 2026-12-20 | v0.4.3: drop rates from LandSandBoat beside mob drops on zone and mob pages and in a column on item pages; footer credits LandSandBoat | Owner request. Rates are LandSandBoat's (HorizonXI may differ, and its own mobs have none); only changed zone files are downloaded again |
| 2026-12-19 | v0.4.2: Items tab and a page per item (drops, steals, fishing, recipes making and using it); mob drops and recipe results and ingredients link to it | Owner request (next patch version). Built from existing data, so nothing new is downloaded |
| 2026-12-19 | v0.4.1: zone pages get collapsible Maps, Mobs and Fishing panels; a Mobs tab and a page per mob, one instance per zone with its own drops; drops and catches link to HXIHelper's pages when it has them | Owner request (next patch version). Zone pages are downloaded once more, since v0.4.0 didn't keep their monster and fishing tables |
| 2026-12-19 | v0.4.0: Areas tab: regions (with outposts), nations and other groups, zones with connections, zone information and maps, from Category:Areas and each zone's and region's page | Owner request (next minor version). Maps are shown from the wiki rather than stored, to keep the data file small; Shadowreign and Adoulin zones skipped because the wiki hides them |
| 2026-12-19 | v0.3.6: the app's diamond icon on each side of the footer line; the right-hand one is a hidden button opening a Data tools dialog with Export wiki data and Update from the wiki; ⟳ Update now only updates from HXIHelper Resources; Import wiki data removed (version, wiki link, runs only on this computer) | Owner request (next patch version) |
| 2026-12-19 | v0.3.5: ✉ Feedback button opening the owner's Google Form (email, bug or use case, description, version pre-filled); answers are appended to the linked HXIHelper Feedback spreadsheet | Owner request (next patch version); the version question was added so bug reports say which version they're about |
| 2026-12-19 | v0.3.4: race badges (original drawings, one per race and sex) replace the job picture on the Profile tab's character tiles, and each tile says how many jobs are at 75 (or the highest job, when none is). Import and Update › From HXIHelper Resources accept the plain `wiki.db` taken out of an export's .zip (still checked for the `hxi_export` table), as the owner hosts it on Google Drive next to the `timestamp` file | Owner request (fix as the next patch version; badges added to the same version, before its release) |
| 2026-12-18 | v0.3.3: Update offers HXIHelper Resources (default: a published export on Google Drive, downloaded only when its timestamp is newer than this copy's data) or the wiki; gearset page drops the Pieces table and gains a Compare panel (piece in the slot, and the one pointed at in the list, with the stat changes); gear lists A-Z in the gearset picker and the profile's gear tabs; Haste and PDT suggestion buttons | Owner request (next patch version). "Last update" taken as the date of the data now loaded, whichever source it came from |
| 2026-12-18 | v0.3.2: the export is a .zip with `wiki.db` and a `timestamp` file (a browser download is one file, so the timestamp goes inside it; old .hxidata exports still import); an Evasion button for gearset suggestions, keeping the weapon slots by default since changing them resets TP | Owner request (next patch version) |
| 2026-12-18 | v0.3.1: fixes the Windows installer build (the crawl delay is re-checked after waiting; the timing test allows for the Windows clock); tests run on Linux and Windows on every push; characters have a race and sex, chosen when created and changeable on the profile | Owner's choices (v0.3.1 rather than re-using v0.3.0) |
| 2026-12-17 | v0.3.0: Export / Import of the wiki data (Export menu next to Update, plus "Load from an export file" on a fresh install's start page); weapon-skill gearset suggestions from the character's own gear, with a per-slot choice and one-step apply | Owner request; owner chose own gear only, and Import in the Export menu + start page |
| 2026-12-17 | v0.2.6: total stats of a gearset's equipped pieces at the top right of the gearset page, gains green and losses red. Situation-only bonuses are listed apart, not added; weapon DMG and Delay aren't summed | Owner request (next patch version) |
| 2026-12-17 | v0.2.5: compact profile page from the design mockup: summary chips, job tiles with an editor row, merit meters, two columns, one-line gear and gearset rows | Owner approved the mockup ("implement this as the next patch version") |
| 2026-12-17 | v0.2.4: a character's gear is shown as one tab per item slot. The slot tabs replace the separate row of slot buttons, and each tab has its own search for adding gear | Owner request; version named by the owner |
| 2026-12-17 | v0.2.3: the wiki's category tables leave some items out (e.g. Novia Earring). The user can add a missing item by pasting its wiki page address; it's downloaded once and kept across Updates. No automatic search for missing items | Owner's choice; version named by the owner |
| 2026-12-17 | v0.2.2: Profile tab (characters, jobs 1–75 with the six beginner jobs at 1, general and job merits, owned gear with quantities, gearsets of owned and usable gear); Skill Ranks panel no longer lists weapons | Owner request; version named by the owner |
| 2026-12-17 | Profile choices: job merits open once a job has reached 75 (remembered even if the level drops); gearsets list usable owned items only, with a toggle for everything owned; "I have this" button on item pages; quantities; click a slot to search gear | Owner's choices |
| 2026-12-16 | v0.2.1: job weapons in collapsible panels (collapsed by default) ordered by skill rank, best first; Jobs tab as a grid of tiles with the wiki's job pictures | Owner feedback; version named by the owner |
| 2026-12-16 | v0.2.0 built: Jobs tab. Job explanations download in the background after the lists (abilities and traits first, then pet commands, then spells); opening a job page fetches its missing pages first and the page reloads itself when they arrive. Pages the wiki doesn't have are shown as "The wiki has no page for this yet" and not asked for again until the wiki lists them | Implementation choices |

## 8. Open questions

- Later: where each piece of gear is stored (inventory, Mog Safe, etc.) was offered for the
  Profile tab and not chosen for v0.2.2.
- Later: automatic scheduled refreshes.
- Later: a "support job" view on job pages (what a job gives as a sub-job at half your level).
  Deferred by the owner on 2026-12-16; it belongs to a later improvement.
- **Before any change that needs data HXIHelper doesn't currently extract from item pages:**
  only parsed results are stored, not the pages themselves, so such a change would mean
  downloading all ~6,100 item pages again (~17 hours). When that comes up, first raise the
  option of keeping a compressed copy of each downloaded page (roughly 30–50 MB). Future changes
  could then re-read the saved pages locally instead of downloading again. Deferred by the owner
  on 2026-12-16.
