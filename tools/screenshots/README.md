# Screenshots for the documentation

These scripts take the screenshots used in the documentation (`docs/_static/img/`) from a running Alliance Auth dev site, so they can be refreshed after UI changes and always look the same.

`owner_poco_option.png` and `discord_notification.png` are not taken by these scripts.

## Prerequisites

- An Alliance Auth dev site with Structures installed in editable mode (`pip install -e`) and a superuser with a main character
- Structures on the dev site from `tools/generators/generate_structures.py`, which also adds tags, tax rates and public customs offices
- Playwright with Chromium, installed into the dev venv from the repo root:

  ```sh
  pip install --group screenshots
  playwright install chromium
  ```

  Installing dependency groups needs pip 25.1 or newer. With an older pip, run `pip install playwright` instead.

## Procedure

Commands with `manage.py` run in the folder of your dev site, all other commands in the repo root. Replace `<repo>` with the path of your clone of this repo.

1. Start the dev site:

   ```sh
   python manage.py runserver
   ```

2. Create the structure fuel alert config shown in `fuel_alert_config`, if it does not exist yet:

   ```sh
   python manage.py shell < <repo>/tools/screenshots/test_data.py
   ```

3. Create a login session for a superuser. Without `SCREENSHOT_USER` the first active superuser with a main character is used. Running it again replaces the previous session:

   ```sh
   SCREENSHOT_USER=<username> python manage.py shell < <repo>/tools/screenshots/make_session.py
   ```

   This writes the session key to `.temp/screenshots/session.json`, which is gitignored.

4. Take the screenshots, either all or only some:

   ```sh
   python tools/screenshots/shoot.py
   python tools/screenshots/shoot.py structure_list statistics
   python tools/screenshots/shoot.py --list
   ```

   They are saved in `.temp/screenshots/`, together with `_contact_sheet.png`, an overview of all screenshots taken.

   Detail modals open from the first row of their tab that has a details button. To use another row, give a text from that row, e.g. `--row structure_fitting=Jita`.

5. Check the screenshots and copy the ones you want to `docs/_static/img/`. Build the docs to make sure all images are found.

6. Delete the login session:

   ```sh
   DELETE_SESSION=1 python manage.py shell < <repo>/tools/screenshots/make_session.py
   ```

## Conventions

- **Look**: dark theme, sidebar collapsed, window 1536 pixels wide at 1.25 scale, which gives images 1920 pixels wide. This matches a 1080p screen with 125% scaling. Use `--width` and `--scale` to change it.
- **Whole pages** (`structure_list`, `jump_gates`, `statistics`, `public_pocos`): with the menu bar, cut off below the page content. `structure_list` shows only 5 rows to keep it short. It is also the image in the README, which loads it from the master branch.
- **Detail modals** (`structure_fitting`, `poco_details`, `starbase_details`): only the modal, on the tab given in `MODALS`.
- **Tags** (`tags_filter`, `tag_labels`): the Tags Filter modal, and the header and first rows of the Upwell table.
- **Admin pages** (`fuel_alert_config`): dark admin, the first structure fuel alert config, 900 pixels wide, cut off below the content.
- **Names**: the file name of each screenshot is the name used with `shoot.py`, e.g. `statistics` becomes `statistics.png`.

To add a screenshot, add it to `PAGES` or `MODALS` in `shoot.py`, or as a new method for other kinds of pages.
