// Unit tests for the shared page helpers in static/js/script.js.
// Run with Node's built-in test runner (no npm packages): node --test "tests/js/*.test.js"
//
// script.js is a plain browser script (no modules), so it is loaded into a separate
// JavaScript context (node:vm) with small stand-ins for the three browser features it
// uses: localStorage, document.getElementById and timers. Timers are Node's mock timers,
// so the alert tests move the clock themselves and never wait or race a real timer.
// (A timer started while mock.timers.tick() runs, like showAlert's 300 ms hide timer that
// the 5 s fade timer starts, only runs on a later tick: the tests step to the fade first.)
'use strict';

const { test, describe, beforeEach, afterEach, mock } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SCRIPT = fs.readFileSync(path.join(__dirname, '../../static/js/script.js'), 'utf8');

// A stand-in for localStorage
class FakeStorage {
    constructor(items = {}) { this.items = new Map(Object.entries(items)); }
    getItem(key) { return this.items.has(key) ? this.items.get(key) : null; }
    setItem(key, value) { this.items.set(key, String(value)); }
    removeItem(key) { this.items.delete(key); }
    clear() { this.items.clear(); }
    keys() { return [...this.items.keys()].sort(); }
}

// A stand-in for an element: only what showAlert/hideAlert touch
function fakeElement(classes = []) {
    const set = new Set(classes);
    return {
        textContent: '',
        scrolled: 0,
        classList: {
            add: (...names) => names.forEach(name => set.add(name)),
            remove: (...names) => names.forEach(name => set.delete(name)),
            contains: name => set.has(name),
        },
        scrollIntoView() { this.scrolled += 1; },
    };
}

// The four alert elements every page has (both alerts start hidden)
function alertPage() {
    return {
        errorAlert: fakeElement(['hidden']), errorMessage: fakeElement(),
        successAlert: fakeElement(['hidden']), successMessage: fakeElement(),
    };
}

// Load script.js into a fresh context and return its helpers. Timers are looked up when
// called, so Node's mock timers (enabled in a test) are the ones used.
function loadScript({ storage = new FakeStorage(), elements = {} } = {}) {
    const context = vm.createContext({
        localStorage: storage,
        document: { getElementById: id => elements[id] || null },
        setTimeout: (...args) => setTimeout(...args),
        clearTimeout: id => clearTimeout(id),
    });
    vm.runInContext(SCRIPT, context, { filename: 'static/js/script.js' });
    return vm.runInContext(`({ apiErrorMessage, parseNumberList, clearSession, readJson,
        showAlert, hideAlert, checkCalculation, SESSION_KEYS, OPERATION_TYPES,
        UNEXPECTED_RESPONSE })`, context);
}

// Values created in the script's context have that context's Array/Object prototypes,
// so they are copied through JSON before comparing with this file's values.
const plain = value => JSON.parse(JSON.stringify(value));

describe('apiErrorMessage', () => {
    const { apiErrorMessage } = loadScript();

    test('returns a string detail as it is (400/401/404 replies)', () => {
        assert.equal(apiErrorMessage({ detail: 'Invalid username or password' }, 'Login failed'),
            'Invalid username or password');
    });

    test('joins a 422 list of messages and drops "Value error, "', () => {
        const data = { detail: [
            { loc: ['body', 'password'], msg: 'String should have at least 8 characters' },
            { loc: ['body'], msg: 'Value error, Passwords do not match' },
        ] };
        assert.equal(apiErrorMessage(data, 'x'),
            'String should have at least 8 characters. Passwords do not match');
    });

    test('never shows [object Object]', () => {
        assert.doesNotMatch(apiErrorMessage({ detail: [{ msg: 'Bad input' }] }, 'x'), /object Object/);
    });

    test('uses the fallback when there is nothing readable', () => {
        for (const data of [null, undefined, {}, { detail: '' }, { detail: [] }, { detail: 42 }]) {
            assert.equal(apiErrorMessage(data, 'Fallback'), 'Fallback');
        }
    });
});

describe('parseNumberList', () => {
    const { parseNumberList } = loadScript();

    test('accepts every valid number format', () => {
        assert.deepEqual(plain(parseNumberList('5, 10.5, -3e2, .5, +4, 5., 1e+21, 1E-7')),
            { numbers: [5, 10.5, -300, 0.5, 4, 5, 1e21, 1e-7] });
        // -0 is checked directly (JSON would turn it into 0)
        assert.ok(Object.is(parseNumberList('-0').numbers[0], -0));
    });

    test('an empty input gives no numbers (callers ask for two)', () => {
        assert.deepEqual(plain(parseNumberList('')), { numbers: [] });
        assert.deepEqual(plain(parseNumberList('   ')), { numbers: [] });
    });

    test('names the first entry that is not a number', () => {
        for (const bad of ['abc', '10px', '0x10', 'Infinity', 'NaN', '1 000', '5 6', '--5',
                           'e5', '1e', '3.14.15']) {
            assert.deepEqual(plain(parseNumberList(`1, ${bad}, zzz`)),
                { error: `"${bad}" is not a valid number.` }, bad);
        }
    });

    test('refuses empty entries (extra commas)', () => {
        for (const text of ['1,,2', '1, 2,', ',1']) {
            assert.deepEqual(plain(parseNumberList(text)),
                { error: 'There is an empty entry: check for extra commas.' }, text);
        }
    });

    test('refuses numbers too large to be finite', () => {
        assert.deepEqual(plain(parseNumberList('1, 1e400')), { error: '"1e400" is too large.' });
    });
});

describe('checkCalculation', () => {
    const { checkCalculation, OPERATION_TYPES } = loadScript();

    test('accepts the four operation types', () => {
        assert.deepEqual(plain(OPERATION_TYPES), ['addition', 'subtraction', 'multiplication', 'division']);
        for (const type of OPERATION_TYPES) {
            assert.equal(checkCalculation(type, [6, 3]), null, type);
        }
    });

    test('refuses an unknown operation type', () => {
        for (const type of ['power', '', undefined, 'Addition']) {
            assert.equal(checkCalculation(type, [1, 2]), 'Please choose a valid operation type.');
        }
    });

    test('refuses 0 and -0 as any divisor', () => {
        for (const numbers of [[10, 0], [10, 2, -0], [0, 0]]) {
            assert.equal(checkCalculation('division', numbers), 'Division by zero is not allowed.');
        }
    });

    test('allows 0 as the first number, and 0 in other operations', () => {
        assert.equal(checkCalculation('division', [0, 5]), null);
        assert.equal(checkCalculation('multiplication', [10, 0]), null);
    });
});

describe('clearSession', () => {
    test('removes the session keys and keeps "Remember me"', () => {
        const storage = new FakeStorage({
            access_token: 'a', refresh_token: 'r', token_expires: 't', user_id: 'u',
            username: 'n', remember_login: 'true', remembered_username: 'alice',
        });
        loadScript({ storage }).clearSession();
        assert.deepEqual(storage.keys(), ['remember_login', 'remembered_username']);
    });

    test('works when nothing is stored', () => {
        const storage = new FakeStorage();
        loadScript({ storage }).clearSession();
        assert.deepEqual(storage.keys(), []);
    });
});

describe('readJson', () => {
    const { readJson } = loadScript();

    test('returns the parsed body', async () => {
        assert.deepEqual(plain(await readJson(new Response('{"detail": "x"}'))), { detail: 'x' });
    });

    test('returns null for an empty, text or HTML body', async () => {
        for (const body of ['', 'Internal Server Error', '<html>Bad gateway</html>']) {
            assert.equal(await readJson(new Response(body)), null, body);
        }
    });
});

describe('showAlert and hideAlert (mock clock)', () => {
    let page;
    let script;

    beforeEach(() => {
        mock.timers.enable({ apis: ['setTimeout'] });
        page = alertPage();
        script = loadScript({ elements: page });
    });
    afterEach(() => mock.timers.reset());

    const shown = kind => !page[`${kind}Alert`].classList.contains('hidden');
    const fading = kind => page[`${kind}Alert`].classList.contains('opacity-0');

    test('shows the message, fades after 5 s and hides 300 ms later', () => {
        script.showAlert('success', 'Saved');
        assert.equal(page.successMessage.textContent, 'Saved');
        assert.ok(shown('success') && !fading('success'));
        mock.timers.tick(4999);
        assert.ok(shown('success') && !fading('success'));
        mock.timers.tick(1);
        assert.ok(shown('success') && fading('success'));
        mock.timers.tick(300);
        assert.ok(!shown('success') && !fading('success'));
    });

    test("an earlier message's timer does not hide a newer one", () => {
        script.showAlert('error', 'First');
        mock.timers.tick(4000);
        script.showAlert('error', 'Second');
        mock.timers.tick(4999);            // 8999 ms after the first message
        assert.ok(shown('error') && !fading('error'));
        assert.equal(page.errorMessage.textContent, 'Second');
        mock.timers.tick(1);               // 5 s after the second message: fading
        assert.ok(shown('error') && fading('error'));
        mock.timers.tick(300);
        assert.ok(!shown('error'));
    });

    test('showing one alert hides the other and stops its timer', () => {
        script.showAlert('success', 'Saved');
        mock.timers.tick(1000);
        script.showAlert('error', 'Failed');
        assert.ok(shown('error') && !shown('success'));
        mock.timers.tick(4000);            // the success timer would have fired here
        assert.ok(shown('error') && !shown('success') && !fading('error'));
        mock.timers.tick(1000);
        assert.ok(fading('error'));
        mock.timers.tick(300);
        assert.ok(!shown('error') && !shown('success'));
    });

    test('a new message during the fade shows it again in full', () => {
        script.showAlert('error', 'First');
        mock.timers.tick(5100);             // fading
        script.showAlert('error', 'Second');
        assert.ok(shown('error') && !fading('error'));
        mock.timers.tick(4999);
        assert.ok(shown('error'));
    });

    test('scrolls the alert into view', () => {
        script.showAlert('success', 'Saved');
        assert.equal(page.successAlert.scrolled, 1);
    });

    test('does nothing on a page without the alert elements', () => {
        const bare = loadScript({ elements: {} });
        assert.doesNotThrow(() => { bare.showAlert('error', 'x'); bare.hideAlert('error'); });
    });
});
