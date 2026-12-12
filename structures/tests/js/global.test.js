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
    constructor(cookie = "") {
        this._cookies = new Map();
        for (const part of cookie.split(";")) {
            if (part.trim()) this._set(part);
        }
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

/** Load global.js like a browser script, with its own document. */
function loadGlobalJs(cookie = "") {
    const context = { document: new FakeDocument(cookie) };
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
