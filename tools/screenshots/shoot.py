"""Take the screenshots for the documentation from a running dev site.

Usage:
    python shoot.py              # all screenshots
    python shoot.py structure_list statistics
    python shoot.py structure_fitting --row structure_fitting=Jita
    python shoot.py --list

Needs a session from make_session.py. See README.md for the full procedure.
"""

import argparse
import json
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

OUT_DIR = Path(__file__).resolve().parents[2] / ".temp" / "screenshots"
STRUCTURE_LIST = "/structures/list"
TALL = 2400  # window height for content longer than a screen
TAG_ROWS = 3  # table rows shown in tag_labels
ADMIN_WIDTH = 900  # window width for admin forms, which are narrow
FUEL_ALERT = (72, 24, 12)  # start, end, repeat of the config from test_data.py

# Whole pages: screenshot name -> (path, tab id or None, table rows or None).
# Shown with the AA menu bar, cut off below the page content.
# Table rows sets the page length of the tab's table, to keep the image short.
PAGES = {
    "jump_gates": (STRUCTURE_LIST, "jump-gates", None),
    "public_pocos": ("/structures/public", None, None),
    "statistics": ("/structures/statistics", None, None),
    "structure_list": (STRUCTURE_LIST, "structures", 5),
}

# Detail modals: screenshot name -> (list tab id, modal id, modal tab id).
# Opened from the first row of the list tab with a details button,
# or from the row given with --row.
# Only the modal is shown.
MODALS = {
    "poco_details": ("orbitals", "modalPocoDetails", "tab-poco-settings"),
    "starbase_details": ("starbases", "modalStarbaseDetail", "tab-starbase-fuel"),
    "structure_fitting": ("structures", "modalUpwellDetails", "tab-structure-fuel"),
}


class Shooter:
    """Takes screenshots of a logged-in dev site."""

    def __init__(self, page: Page | None, base_url: str, width: int, rows: dict):
        """Page can be None when only listing the screenshots."""
        self.page = page
        self.base_url = base_url
        self.width = width
        self.rows = rows

    def open(self, path: str):
        """Open a page with the AA sidebar collapsed."""
        self.page.goto(f"{self.base_url}{path}", wait_until="networkidle")
        # The sidebar starts collapsed when the user has turned on "minimize sidebar"
        if self.page.locator("#sidebar.show").count():
            self.page.locator("a.navbar-brand[data-bs-target='#sidebar']").click()
            self.page.wait_for_timeout(600)

    def show_tab(self, tab: str):
        """Activate a tab and wait for its table to load."""
        self.page.locator(f"[data-bs-target='#{tab}']").click()
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_timeout(800)

    def settle(self):
        """Move the mouse away and let animations finish."""
        self.page.mouse.move(0, 0)  # no hover effects
        self.page.wait_for_timeout(300)

    def clip_to(self, path: Path, bottom: float, margin: int):
        """Save the full window width down to the given bottom."""
        self.page.screenshot(
            path=path,
            full_page=True,
            clip={"x": 0, "y": 0, "width": self.width, "height": bottom + margin},
        )

    def whole_page(self, path: Path, url: str, tab: str | None, rows: int | None):
        """With the AA menu bar, cut off below the page content."""
        self.open(url)
        if tab:
            self.show_tab(tab)
        if rows:
            # the length menu has no option for rows, so add one to show it there
            self.page.evaluate(
                """([tab, rows]) => {
                    const select = document.querySelector(`#${tab} select[name$="_length"]`);
                    select.prepend(new Option(rows, rows));
                    select.value = rows;
                    $(`#${tab} table.dataTable`).DataTable().page.len(rows).draw();
                }""",
                [tab, rows],
            )
        self.settle()
        bottom = self.page.evaluate(
            "() => document.querySelector('.nav-padding > .my-3')"
            ".getBoundingClientRect().bottom"
        )
        self.clip_to(path, bottom, 16)

    def modal(self, path: Path, name: str, tab: str, modal: str, modal_tab: str):
        """Only the modal, without the page behind it."""
        self.open(STRUCTURE_LIST)
        self.show_tab(tab)
        button = self.page.locator(f"[data-bs-target='#{modal}']")
        # unfitted structures have no details button
        rows = self.page.locator(f"#{tab} tbody tr").filter(has=button)
        if row_text := self.rows.get(name):
            rows = rows.filter(has_text=row_text)
        rows.first.locator(button).click()
        self.page.locator(f"#{modal}.show").wait_for()
        self.page.locator(f"#{modal} [data-bs-target='#{modal_tab}']").click()
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_timeout(800)
        self.settle()
        self.page.locator(f"#{modal} .modal-content").screenshot(path=path)

    def tags_filter(self, path: Path):
        """Only the Tags Filter modal."""
        self.open(STRUCTURE_LIST)
        self.page.locator("[data-bs-target='#modalTagsFilter']").click()
        self.page.locator("#modalTagsFilter.show").wait_for()
        self.page.wait_for_timeout(500)
        self.settle()
        self.page.locator("#modalTagsFilter .modal-content").screenshot(path=path)

    def tag_labels(self, path: Path):
        """Header and first rows of the Upwell table, to show the tags."""
        self.open(STRUCTURE_LIST)
        self.show_tab("structures")
        self.settle()
        box = self.page.evaluate(
            """(rows) => {
                const table = document.querySelector('#structures table.dataTable');
                const head = table.tHead.getBoundingClientRect();
                const last = table.tBodies[0].rows[rows - 1].getBoundingClientRect();
                return {x: head.left, y: head.top, width: head.width,
                        height: last.bottom - head.top};
            }""",
            TAG_ROWS,
        )
        self.page.screenshot(path=path, full_page=True, clip=box)

    def fuel_alert_config(self, path: Path):
        """Change form of the fuel alert config from test_data.py, cut off below it."""
        self.page.set_viewport_size({"width": ADMIN_WIDTH, "height": 700})
        self.page.goto(
            f"{self.base_url}/admin/structures/fuelalertconfig/"
            f"?start={FUEL_ALERT[0]}&end={FUEL_ALERT[1]}&repeat={FUEL_ALERT[2]}",
            wait_until="networkidle",
        )
        self.page.locator("#result_list tbody tr a").first.click()
        self.page.wait_for_load_state("networkidle")
        self.settle()
        bottom = self.page.evaluate(
            """() => Math.max(...[...document.querySelectorAll('#content *')]
                .filter(e => e.offsetParent !== null)
                .map(e => e.getBoundingClientRect().bottom))"""
        )
        self.page.screenshot(
            path=path,
            full_page=True,
            clip={"x": 0, "y": 0, "width": ADMIN_WIDTH, "height": bottom + 24},
        )
        self.page.set_viewport_size({"width": self.width, "height": TALL})


def all_shots(shooter: Shooter) -> dict:
    """Return all screenshots as name -> function taking the output path."""
    shots = {}
    for name, args in PAGES.items():
        shots[name] = lambda path, args=args: shooter.whole_page(path, *args)
    for name, args in MODALS.items():
        shots[name] = lambda path, name=name, args=args: shooter.modal(
            path, name, *args
        )
    shots["tags_filter"] = shooter.tags_filter
    shots["tag_labels"] = shooter.tag_labels
    shots["fuel_alert_config"] = shooter.fuel_alert_config
    return dict(sorted(shots.items()))


def write_contact_sheet(page: Page, names: list[str]):
    """Write an overview of all screenshots to check them at a glance."""
    cells = "".join(
        f'<figure><figcaption>{name}</figcaption><img src="{name}.png"></figure>'
        for name in names
    )
    html_file = OUT_DIR / "_contact_sheet.html"
    html_file.write_text(
        "<html><body style='margin:0;font:14px sans-serif'>"
        "<style>figure{margin:0} img{width:100%;border:1px solid #999}</style>"
        "<div style='display:grid;grid-template-columns:repeat(4,1fr);"
        f"gap:8px;padding:8px'>{cells}</div></body></html>"
    )
    page.set_viewport_size({"width": 1800, "height": 1000})
    page.goto(html_file.as_uri())
    page.wait_for_timeout(500)
    page.screenshot(path=OUT_DIR / "_contact_sheet.png", full_page=True)


def parse_rows(parser: argparse.ArgumentParser, values: list[str]) -> dict:
    """Parse --row values of the form name=text."""
    rows = {}
    for value in values:
        name, sep, text = value.partition("=")
        if not sep or name not in MODALS:
            parser.error(f"--row needs <modal screenshot>=<text>, got: {value}")
        rows[name] = text
    return rows


def main():
    """Take the screenshots given on the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", help="screenshots to take (default: all)")
    parser.add_argument("--list", action="store_true", help="list all screenshots")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--width", type=int, default=1536, help="window width in CSS pixels"
    )
    parser.add_argument(
        "--scale", type=float, default=1.25, help="device pixel ratio (browser zoom)"
    )
    parser.add_argument(
        "--row",
        action="append",
        default=[],
        metavar="NAME=TEXT",
        help="open a modal from the row containing TEXT, e.g. structure_fitting=Jita",
    )
    args = parser.parse_args()
    rows = parse_rows(parser, args.row)

    if args.list:
        print("\n".join(all_shots(Shooter(None, args.base_url, args.width, rows))))
        return

    session = json.loads((OUT_DIR / "session.json").read_text())
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            viewport={"width": args.width, "height": TALL},
            device_scale_factor=args.scale,
            color_scheme="dark",  # dark Django admin
        )
        context.add_init_script(  # collapse the Django admin sidebar
            "localStorage.setItem('django.admin.navSidebarIsOpen', 'false')"
        )
        context.add_cookies(
            [
                {
                    "name": session["cookie_name"],
                    "value": session["session_key"],
                    "url": args.base_url,
                }
            ]
        )
        page = context.new_page()
        shooter = Shooter(page, args.base_url, args.width, rows)
        shots = all_shots(shooter)

        names = args.names or list(shots)
        unknown = set(names) - set(shots)
        if unknown:
            parser.error(f"unknown screenshots: {', '.join(sorted(unknown))}")

        for name in names:
            shots[name](OUT_DIR / f"{name}.png")
            print(f"saved {name}.png")

        write_contact_sheet(page, names)
        print(f"Screenshots and contact sheet are in {OUT_DIR}")
        browser.close()


if __name__ == "__main__":
    main()
