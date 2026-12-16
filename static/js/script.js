// Shared helpers for the page scripts.

// Turn an API error response into readable text.
// FastAPI returns `detail` as a string for HTTPException errors (e.g. 400, 401),
// but as a list of objects for 422 validation errors; passing that list to
// `new Error()` is what showed "[object Object]".
function apiErrorMessage(data, fallback) {
    const detail = data && data.detail;
    if (typeof detail === 'string' && detail) {
        return detail;
    }
    if (Array.isArray(detail) && detail.length) {
        return detail
            .map(item => String((item && item.msg) || item).replace(/^Value error, /, ''))
            .join('. ');
    }
    return fallback;
}

// Parse a comma-separated list such as "5, 10.5, -3e2" into numbers.
// Every entry must be a whole, valid, finite number. (parseFloat alone reads "10px" as
// 10, and the pages used to drop entries like "abc" silently, so "5, abc, 10px" was
// calculated as 5 + 10.) Returns { numbers } or { error } naming the first bad entry.
// An empty input gives { numbers: [] }, so callers can show their own
// "at least two numbers" message.
function parseNumberList(text) {
    const entries = String(text).split(',').map(entry => entry.trim());
    if (entries.length === 1 && entries[0] === '') {
        return { numbers: [] };
    }
    const numbers = [];
    for (const entry of entries) {
        if (entry === '') {
            return { error: 'There is an empty entry: check for extra commas.' };
        }
        // Checked with a pattern first: Number() also accepts "", "0x10" and "Infinity"
        if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(entry)) {
            return { error: `"${entry}" is not a valid number.` };
        }
        const value = Number(entry);
        if (!Number.isFinite(value)) {
            return { error: `"${entry}" is too large.` };
        }
        numbers.push(value);
    }
    return { numbers };
}

// Log out locally: remove the session keys that login.html stores, and keep the
// "Remember me" keys (remember_login, remembered_username), so the login form can still
// fill in the username. (localStorage.clear() used to wipe those too.)
// 'refresh_token' is no longer stored (refresh tokens were removed) but stays in the
// list, so logging out also clears one left by an older version of the page.
const SESSION_KEYS = ['access_token', 'refresh_token', 'token_expires', 'user_id', 'username'];

function clearSession() {
    SESSION_KEYS.forEach(key => localStorage.removeItem(key));
}

// Read a fetch response's body as JSON. Returns null when the body is empty or is not
// JSON, e.g. a plain-text "Internal Server Error" page or a proxy's HTML error page.
// (response.json() throws there, and pages used to show the parser's message, such as
// 'Unexpected token 'I', "Internal S"... is not valid JSON'.)
async function readJson(response) {
    try {
        return await response.json();
    } catch {
        return null;
    }
}

// Shown when a successful response has no usable JSON body
const UNEXPECTED_RESPONSE = 'The server sent an unexpected response. Please try again.';

// Show a page's error or success alert (#errorAlert/#errorMessage or
// #successAlert/#successMessage), hide the other one, and hide it again after 5 seconds.
// Each alert keeps a single timer, so the timer of an earlier message cannot hide a
// newer one early, and the two alerts are never shown together.
const alertTimers = {};

function hideAlert(kind) {
    clearTimeout(alertTimers[kind]);
    const alertBox = document.getElementById(`${kind}Alert`);
    if (alertBox) {
        alertBox.classList.add('hidden');
        alertBox.classList.remove('opacity-0');
    }
}

function showAlert(kind, message) {
    const alertBox = document.getElementById(`${kind}Alert`);
    const alertText = document.getElementById(`${kind}Message`);
    if (!alertBox || !alertText) {
        return;
    }
    hideAlert(kind === 'error' ? 'success' : 'error');
    clearTimeout(alertTimers[kind]);

    alertText.textContent = message;
    alertBox.classList.remove('hidden', 'opacity-0');
    alertTimers[kind] = setTimeout(() => {
        alertBox.classList.add('opacity-0');  // fade out, then hide
        alertTimers[kind] = setTimeout(() => hideAlert(kind), 300);
    }, 5000);

    alertBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

// The operation types the server accepts (app/schemas/calculation.py CalculationType)
const OPERATION_TYPES = ['addition', 'subtraction', 'multiplication', 'division', 'power', 'modulus'];

// Check a calculation before it is sent. Returns an error message, or null if it is
// fine. (The server checks the same things; this saves a request and answers at once.)
function checkCalculation(type, numbers) {
    if (!OPERATION_TYPES.includes(type)) {
        return 'Please choose a valid operation type.';
    }
    // Every number after the first is a divisor (0 and -0 alike)
    if ((type === 'division' || type === 'modulus')
            && numbers.slice(1).some(number => number === 0)) {
        return 'Division by zero is not allowed.';
    }
    // Power, left to right: the same two rules as the server (app/models/calculation.py
    // Power), checked on the running result, so 2, 3, 0.5 is fine but -2, 3, 0.5 is not
    // ((-2)^3 = -8, and -8 has no real square root). Results that are too large are
    // left to the server, as for the other types.
    if (type === 'power' && numbers.length) {
        let result = numbers[0];
        for (const exponent of numbers.slice(1)) {
            if (result === 0 && exponent < 0) {
                return 'Zero cannot be raised to a negative power.';
            }
            if (result < 0 && !Number.isInteger(exponent)) {
                return 'A negative number cannot be raised to a fractional power.';
            }
            result = Math.pow(result, exponent);
        }
    }
    return null;
}

// ---- Reports page helpers (templates/reports.html) -------------------------------------

// A Date's local calendar day as "YYYY-MM-DD" (the format of <input type="date">).
function localDateString(date) {
    const pad = number => String(number).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

// Midnight at the start of a local "YYYY-MM-DD" day, or null if it is not a real date
// (e.g. "2026-02-30").
function localMidnight(day) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(day));
    if (!match) {
        return null;
    }
    const [year, month, date] = match.slice(1).map(Number);
    const midnight = new Date(year, month - 1, date);
    const real = midnight.getFullYear() === year && midnight.getMonth() === month - 1
        && midnight.getDate() === date;
    return real ? midnight : null;
}

// Turn the period form's days (local "YYYY-MM-DD"; either may be empty) into the API's
// period: { start, end } as UTC ISO times, or { error }. `today` is the local today.
// start is local midnight of the first day; end is local midnight after the last day
// (the API's end is exclusive), so the whole last day is included. Converting local
// days to UTC here avoids the "hours off" problem of #24. The server checks start < end
// too; this answers at once and sends nothing for a bad period.
function periodToRange(from, to, today) {
    const fromDay = from ? localMidnight(from) : undefined;
    const toDay = to ? localMidnight(to) : undefined;
    if (fromDay === null || toDay === null) {
        return { error: 'Please enter a valid date.' };
    }
    if ((from && from > today) || (to && to > today)) {
        return { error: 'Dates cannot be in the future.' };
    }
    if (from && to && from > to) {
        return { error: 'The start date must be on or before the end date.' };
    }
    const range = {};
    if (fromDay) {
        range.start = fromDay.toISOString();
    }
    if (toDay) {
        toDay.setDate(toDay.getDate() + 1);  // the next local midnight (DST-safe)
        range.end = toDay.toISOString();
    }
    return range;
}

// A number for display, used for every result the pages show (dashboard, View, Edit
// preview, Reports): thousands separators and up to 6 decimals (1,200,000 and
// 0.333333), or a short exponent form for very large or very small values (results can
// be up to ~1.8e308): 1.7e+308, 1.25e-4. "—" when there is no value. Pages put the
// exact value in a tooltip (title) where rounding could hide digits.
function formatNumber(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        return '—';
    }
    const size = Math.abs(value);
    if (size >= 1e15 || (size > 0 && size < 1e-4)) {
        return value.toExponential(4).replace(/\.?0+e/, 'e');
    }
    return value.toLocaleString('en-US', { maximumFractionDigits: 6 });
}

// A type's share of all calculations, as a whole percentage (0 when there are none).
function shareOfTotal(count, total) {
    return total > 0 ? Math.round((count * 100) / total) : 0;
}
