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
const OPERATION_TYPES = ['addition', 'subtraction', 'multiplication', 'division'];

// Check a calculation before it is sent. Returns an error message, or null if it is
// fine. (The server checks the same things; this saves a request and answers at once.)
function checkCalculation(type, numbers) {
    if (!OPERATION_TYPES.includes(type)) {
        return 'Please choose a valid operation type.';
    }
    // Every number after the first is a divisor (0 and -0 alike)
    if (type === 'division' && numbers.slice(1).some(number => number === 0)) {
        return 'Division by zero is not allowed.';
    }
    return null;
}
