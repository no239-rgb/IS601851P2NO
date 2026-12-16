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

// One fixed timezone (with a daylight-saving change) for the Reports date helpers, so
// the results don't depend on the machine running the tests.
process.env.TZ = 'America/New_York';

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
        UNEXPECTED_RESPONSE, localDateString, localMidnight, periodToRange, formatNumber,
        shareOfTotal })`, context);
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

    test('accepts the six operation types', () => {
        assert.deepEqual(plain(OPERATION_TYPES),
            ['addition', 'subtraction', 'multiplication', 'division', 'power', 'modulus']);
        for (const type of OPERATION_TYPES) {
            assert.equal(checkCalculation(type, [6, 3]), null, type);
        }
    });

    test('refuses an unknown operation type', () => {
        for (const type of ['logarithm', '', undefined, 'Addition']) {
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
        assert.equal(checkCalculation('power', [10, 0]), null);       // 10^0 = 1
    });

    test('modulus: refuses 0 and -0 as any divisor, like division', () => {
        for (const numbers of [[10, 0], [10, 3, -0]]) {
            assert.equal(checkCalculation('modulus', numbers), 'Division by zero is not allowed.');
        }
        assert.equal(checkCalculation('modulus', [0, 5]), null);
        assert.equal(checkCalculation('modulus', [-7, 3]), null);
    });

    test('power: the same rules as the server, on the running result', () => {
        assert.equal(checkCalculation('power', [2, 3, 2]), null);
        assert.equal(checkCalculation('power', [4, 0.5]), null);          // square root
        assert.equal(checkCalculation('power', [-2, 3]), null);           // whole exponent
        assert.equal(checkCalculation('power', [0, 2]), null);
        assert.equal(checkCalculation('power', [0, -1]),
            'Zero cannot be raised to a negative power.');
        assert.equal(checkCalculation('power', [-8, 1 / 3]),
            'A negative number cannot be raised to a fractional power.');
        // (-2)^3 = -8, then -8^0.5: refused at the second step
        assert.equal(checkCalculation('power', [-2, 3, 0.5]),
            'A negative number cannot be raised to a fractional power.');
        // 2^-1 = 0.5, then 0.5^-2 = 4: fine (zero only matters when the result is 0)
        assert.equal(checkCalculation('power', [2, -1, -2]), null);
        // Too large is left to the server (as for the other types)
        assert.equal(checkCalculation('power', [10, 400]), null);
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

describe('Reports: dates and periods (America/New_York)', () => {
    const { localDateString, localMidnight, periodToRange } = loadScript();
    const TODAY = '2026-12-16';

    test('localDateString gives the local calendar day', () => {
        // 03:00 UTC on Dec 16 is still Dec 15 in New York
        assert.equal(localDateString(new Date('2026-12-16T03:00:00Z')), '2026-12-15');
        assert.equal(localDateString(new Date('2026-03-05T12:00:00Z')), '2026-03-05');
    });

    test('localMidnight refuses dates that do not exist', () => {
        for (const bad of ['2026-02-30', '2026-13-01', '2026-1-5', '', 'abc', '2026-12-16T00:00']) {
            assert.equal(localMidnight(bad), null, bad);
        }
        assert.equal(localMidnight('2024-02-29').toISOString(), '2024-02-29T05:00:00.000Z');
    });

    test('no dates means all time', () => {
        assert.deepEqual(plain(periodToRange('', '', TODAY)), {});
    });

    test('local days become UTC, and the last day is included in full', () => {
        assert.deepEqual(plain(periodToRange('2026-12-01', '2026-12-16', TODAY)),
            { start: '2026-12-01T05:00:00.000Z', end: '2026-12-17T05:00:00.000Z' });
    });

    test('one day: from and to the same day', () => {
        assert.deepEqual(plain(periodToRange('2026-12-16', '2026-12-16', TODAY)),
            { start: '2026-12-16T05:00:00.000Z', end: '2026-12-17T05:00:00.000Z' });
    });

    test('only a start, or only an end', () => {
        assert.deepEqual(plain(periodToRange('2026-12-01', '', TODAY)),
            { start: '2026-12-01T05:00:00.000Z' });
        assert.deepEqual(plain(periodToRange('', '2026-12-01', TODAY)),
            { end: '2026-12-02T05:00:00.000Z' });
    });

    test('a day with a daylight-saving change ends at the right midnight', () => {
        // Clocks go forward on 8 March 2026: midnight is 05:00Z before, 04:00Z after
        assert.deepEqual(plain(periodToRange('2026-03-08', '2026-03-08', TODAY)),
            { start: '2026-03-08T05:00:00.000Z', end: '2026-03-09T04:00:00.000Z' });
    });

    test('refuses a start after the end', () => {
        assert.deepEqual(plain(periodToRange('2026-12-10', '2026-12-01', TODAY)),
            { error: 'The start date must be on or before the end date.' });
    });

    test('refuses future dates', () => {
        for (const [from, to] of [['2026-12-17', ''], ['', '2026-12-17'], ['2026-12-01', '2999-01-01']]) {
            assert.deepEqual(plain(periodToRange(from, to, TODAY)),
                { error: 'Dates cannot be in the future.' }, `${from}..${to}`);
        }
    });

    test('refuses dates that do not exist', () => {
        assert.deepEqual(plain(periodToRange('2026-02-30', '', TODAY)),
            { error: 'Please enter a valid date.' });
        assert.deepEqual(plain(periodToRange('', 'tomorrow', TODAY)),
            { error: 'Please enter a valid date.' });
    });
});

describe('Reports: numbers', () => {
    const { formatNumber, shareOfTotal } = loadScript();

    test('formatNumber: ordinary values with separators and up to 6 decimals', () => {
        assert.equal(formatNumber(0), '0');
        assert.equal(formatNumber(7.25), '7.25');
        assert.equal(formatNumber(1234567.891), '1,234,567.891');
        assert.equal(formatNumber(1 / 3), '0.333333');
        assert.equal(formatNumber(-42), '-42');
    });

    test('formatNumber: huge and tiny values in short exponent form', () => {
        assert.equal(formatNumber(1.7e308), '1.7e+308');
        assert.equal(formatNumber(1e15), '1e+15');
        assert.equal(formatNumber(-1.23456789e20), '-1.2346e+20');
        assert.equal(formatNumber(1.5e-9), '1.5e-9');
        assert.equal(formatNumber(0.0000125), '1.25e-5');  // below 0.0001
        assert.equal(formatNumber(0.000125), '0.000125');  // just above it: plain
    });

    test('formatNumber: the edges of the plain form', () => {
        assert.equal(formatNumber(999999999999999), '999,999,999,999,999');
        assert.equal(formatNumber(0.0001), '0.0001');
        assert.equal(formatNumber(0.0012345), '0.001235');  // rounded to 6 decimals
        assert.equal(formatNumber(1200000), '1,200,000');
    });

    test('formatNumber: a dash when there is no value', () => {
        for (const value of [null, undefined, NaN, Infinity, '5']) {
            assert.equal(formatNumber(value), '—', String(value));
        }
    });

    test('shareOfTotal: whole percentages, 0 when there is nothing', () => {
        assert.equal(shareOfTotal(1, 3), 33);
        assert.equal(shareOfTotal(2, 3), 67);
        assert.equal(shareOfTotal(4, 4), 100);
        assert.equal(shareOfTotal(0, 0), 0);
    });
});
