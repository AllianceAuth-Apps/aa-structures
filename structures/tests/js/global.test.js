/* Tests for structures/static/structures/js/global.js */

"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { describe, test } = require("node:test");
const vm = require("node:vm");

const GLOBAL_JS = path.join(
    __dirname,
    "../../static/structures/js/global.js"
);

/**
 * Cookie jar that behaves like document.cookie in a browser:
 * writing sets one cookie, reading returns all as "a=1; b=2".
 */
class FakeDocument {
    constructor(cookie = "", tabIds = []) {
        this._cookies = new Map();
        for (const part of cookie.split(";")) {
            if (part.trim()) this._set(part);
        }
        this.tabs = tabIds.map((id) => new FakeTabButton(id));
    }

    /** Supports only the selectors for tab buttons. */
    querySelector(selector) {
        const match = selector.match(
            /^button\[data-bs-toggle="tab"\]\[data-bs-target="#([^"]*)"\]$/
        );
        if (!match) throw new Error(`Unsupported selector: ${selector}`);
        const target = `#${match[1]}`;
        return this.tabs.find((tab) => tab.dataset.bsTarget === target) ?? null;
    }

    querySelectorAll(selector) {
        if (selector !== 'button[data-bs-toggle="tab"]') {
            throw new Error(`Unsupported selector: ${selector}`);
        }
        return this.tabs;
    }

    get cookie() {
        return Array.from(this._cookies, ([k, v]) => `${k}=${v}`).join("; ");
    }

    set cookie(value) {
        this._set(value.split(";")[0]);
    }

    _set(pair) {
        const idx = pair.indexOf("=");
        this._cookies.set(pair.slice(0, idx).trim(), pair.slice(idx + 1));
    }
}

/**
 * Stand-in for jQuery: only $(element).html(value),
 * which stores the value in element.html.
 */
function fakeJQuery(element) {
    return {
        html: (value) => {
            element.html = value;
        },
    };
}

/**
 * Stand-in for a DataTables API with one column.
 * Rows hidden by a search are left out when the search is applied.
 */
class FakeDataTableApi {
    constructor(allRows, searchedRows = allRows) {
        this.allRows = allRows;
        this.searchedRows = searchedRows;
        this.footerElement = {};
    }

    column(idx, options = {}) {
        const rows =
            options.search === "applied" ? this.searchedRows : this.allRows;
        return {
            data: () => rows,
            footer: () => this.footerElement,
        };
    }
}

/** Stand-in for a table row element with only classList. */
class FakeRow {
    constructor() {
        this._classes = new Set();
        this.classList = {
            add: (name) => this._classes.add(name),
            contains: (name) => this._classes.has(name),
        };
    }
}

/** Stand-in for a Bootstrap tab button. */
class FakeTabButton {
    constructor(id) {
        this.dataset = { bsTarget: `#${id}` };
        this._listeners = {};
    }

    addEventListener(type, listener) {
        (this._listeners[type] ??= []).push(listener);
    }

    /** Fire an event like Bootstrap does after the tab was shown. */
    dispatch(type) {
        for (const listener of this._listeners[type] ?? []) {
            listener({ target: this });
        }
    }
}

/** Stand-in for Bootstrap, which records the ids of the tabs shown. */
function fakeBootstrap() {
    const shownTabIds = [];
    return {
        shownTabIds,
        Tab: {
            getOrCreateInstance: (button) => ({
                show: () => shownTabIds.push(button.dataset.bsTarget.slice(1)),
            }),
        },
    };
}

/** Load global.js like a browser script, with its own document. */
function loadGlobalJs(cookie = "", tabIds = []) {
    const context = {
        document: new FakeDocument(cookie, tabIds),
        $: fakeJQuery,
        bootstrap: fakeBootstrap(),
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync(GLOBAL_JS, "utf8"), context);
    return context;
}

describe("getCookie", () => {
    test("should return value of matching cookie", () => {
        // given
        const ctx = loadGlobalJs("alpha=1; structures_last_tab_id=pocos");
        // when
        const result = ctx.getCookie("structures_last_tab_id");
        // then
        assert.equal(result, "pocos");
    });

    test("should return empty string when cookie not found", () => {
        // given
        const ctx = loadGlobalJs("alpha=1");
        // when
        const result = ctx.getCookie("structures_last_tab_id");
        // then
        assert.equal(result, "");
    });

    test("should decode encoded value", () => {
        // given
        const ctx = loadGlobalJs("alpha=hello%20world");
        // when
        const result = ctx.getCookie("alpha");
        // then
        assert.equal(result, "hello world");
    });

    test("should return value when another cookie has a bare %", () => {
        // given
        const ctx = loadGlobalJs("foo=100%; structures_last_tab_id=pocos");
        // when
        const result = ctx.getCookie("structures_last_tab_id");
        // then
        assert.equal(result, "pocos");
    });

    test("should return empty string when value can not be decoded", () => {
        // given
        const ctx = loadGlobalJs("structures_last_tab_id=100%");
        // when
        const result = ctx.getCookie("structures_last_tab_id");
        // then
        assert.equal(result, "");
    });
});

describe("setCookie", () => {
    test("should store value that getCookie can read back", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        ctx.setCookie("structures_last_tab_id", "jump-gates", 6);
        // then
        assert.equal(ctx.getCookie("structures_last_tab_id"), "jump-gates");
    });
});

describe("parseNumber", () => {
    test("should return number unchanged", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const result = ctx.parseNumber(1.5);
        // then
        assert.equal(result, 1.5);
    });

    test("should remove thousands separators and dollar sign", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const result = ctx.parseNumber("$1,234");
        // then
        assert.equal(result, 1234);
    });

    test("should return zero for values that are not number or string", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const results = [null, undefined, true, {}].map(ctx.parseNumber);
        // then
        assert.deepEqual(results, [0, 0, 0, 0]);
    });

    test("should parse negative numbers", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const result = ctx.parseNumber("-1,234");
        // then
        assert.equal(result, -1234);
    });

    test("should parse decimals", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const result = ctx.parseNumber("1,234.5");
        // then
        assert.equal(result, 1234.5);
    });

    test("should return zero for empty or blank strings", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const results = ["", "   "].map(ctx.parseNumber);
        // then
        assert.deepEqual(results, [0, 0]);
    });

    test("should return NaN for text that is not a number", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const results = ["abc", "12abc", "5 ISK"].map(ctx.parseNumber);
        // then
        assert.ok(results.every(Number.isNaN));
    });

    test("should return NaN for spaces as thousands separator", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const results = ["1 234", "1\u00a0234"].map(ctx.parseNumber);
        // then
        assert.ok(results.every(Number.isNaN));
    });

    test("should return NaN unchanged", () => {
        // given
        const ctx = loadGlobalJs();
        // when
        const result = ctx.parseNumber(NaN);
        // then
        assert.ok(Number.isNaN(result));
    });
});

describe("dataTableFooterSumColumn", () => {
    test("should write sum of numbers into footer", () => {
        // given
        const ctx = loadGlobalJs();
        const api = new FakeDataTableApi([1000, 200, 34]);
        // when
        ctx.dataTableFooterSumColumn(api, 1);
        // then
        assert.equal(api.footerElement.html, "1,234");
    });

    test("should sum formatted number strings", () => {
        // given
        const ctx = loadGlobalJs();
        const api = new FakeDataTableApi(["1,000", "$200", "34"]);
        // when
        ctx.dataTableFooterSumColumn(api, 1);
        // then
        assert.equal(api.footerElement.html, "1,234");
    });

    test("should count other values as zero", () => {
        // given
        const ctx = loadGlobalJs();
        const api = new FakeDataTableApi([5, null, undefined, true]);
        // when
        ctx.dataTableFooterSumColumn(api, 1);
        // then
        assert.equal(api.footerElement.html, "5");
    });

    test("should sum only rows that match the search", () => {
        // given
        const ctx = loadGlobalJs();
        const api = new FakeDataTableApi([1, 2, 3], [1, 2]);
        // when
        ctx.dataTableFooterSumColumn(api, 1);
        // then
        assert.equal(api.footerElement.html, "3");
    });

    test("should write zero for an empty column", () => {
        // given
        const ctx = loadGlobalJs();
        const api = new FakeDataTableApi([]);
        // when
        ctx.dataTableFooterSumColumn(api, 1);
        // then
        assert.equal(api.footerElement.html, "0");
    });
});

describe("markReinforcedRow", () => {
    test("should mark row of reinforced structure", () => {
        // given
        const ctx = loadGlobalJs();
        const row = new FakeRow();
        // when
        ctx.markReinforcedRow(row, { is_reinforced: true });
        // then
        assert.ok(row.classList.contains("structure-reinforced"));
    });

    test("should not mark row of structure that is not reinforced", () => {
        // given
        const ctx = loadGlobalJs();
        const row = new FakeRow();
        // when
        ctx.markReinforcedRow(row, { is_reinforced: false });
        // then
        assert.ok(!row.classList.contains("structure-reinforced"));
    });
});

describe("showLastTab", () => {
    const TAB_IDS = ["structures", "pocos", "starbases"];

    test("should show tab from cookie", () => {
        // given
        const ctx = loadGlobalJs("last_tab=pocos", TAB_IDS);
        // when
        ctx.showLastTab("last_tab", "structures");
        // then
        assert.deepEqual(ctx.bootstrap.shownTabIds, ["pocos"]);
    });

    test("should show default tab when there is no cookie", () => {
        // given
        const ctx = loadGlobalJs("", TAB_IDS);
        // when
        ctx.showLastTab("last_tab", "structures");
        // then
        assert.deepEqual(ctx.bootstrap.shownTabIds, ["structures"]);
    });

    test("should show no tab when tab from cookie does not exist", () => {
        // given
        const ctx = loadGlobalJs("last_tab=unknown", TAB_IDS);
        // when
        ctx.showLastTab("last_tab", "structures");
        // then
        assert.deepEqual(ctx.bootstrap.shownTabIds, []);
    });
});

describe("rememberTabs", () => {
    test("should store id of shown tab in cookie", () => {
        // given
        const ctx = loadGlobalJs("", ["structures", "pocos"]);
        ctx.rememberTabs("last_tab", 6);
        // when
        ctx.document.tabs[1].dispatch("shown.bs.tab");
        // then
        assert.equal(ctx.getCookie("last_tab"), "pocos");
    });
});
