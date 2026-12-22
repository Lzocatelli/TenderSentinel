// Helpers for templates that build markup as strings and assign it to
// innerHTML. Anything not written by us (SAM.gov fields, AI output, user
// input) must go through one of these first.

function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value).replace(/[&<>"']/g, ch => (
        {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]
    ));
}

// Copy of obj with every string field escaped; numbers, booleans and null
// pass through so callers can still compare and format them.
function escapeFields(obj) {
    return Object.fromEntries(Object.entries(obj).map(
        ([key, value]) => [key, typeof value === 'string' ? escapeHtml(value) : value]
    ));
}

// The URL if it is absolute http(s), otherwise ''. Blocks javascript: links,
// which escaping alone does not. Not escaped: still pass it to escapeHtml.
function safeUrl(url) {
    try {
        return ['http:', 'https:'].includes(new URL(url).protocol) ? url : '';
    } catch (err) {
        return '';
    }
}
