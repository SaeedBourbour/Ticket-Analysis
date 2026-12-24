/**
 * Background session + CSRF refresh so idle form work is not interrupted.
 * Server still enforces SESSION_IDLE_TIMEOUT when pings stop (tab closed / away).
 *
 * A slash bounce (IIS 308 / Django 301) or an opaque redirect is not a logout.
 * Only a JSON body with session_expired=true ends the browser session.
 */
(function () {
    'use strict';

    var scriptEl = document.getElementById('sessionKeepaliveScript');
    if (!scriptEl) return;

    var refreshUrl = scriptEl.getAttribute('data-refresh-url') || '';
    var loginUrl = scriptEl.getAttribute('data-login-url') || '/login/';
    var intervalSec = parseInt(scriptEl.getAttribute('data-interval-seconds') || '600', 10);
    if (!refreshUrl || intervalSec < 60) return;

    var refreshInFlight = false;
    var redirecting = false;

    function applyCsrfToken(token) {
        if (!token) return;
        document.querySelectorAll('input[name="csrfmiddlewaretoken"]').forEach(function (el) {
            el.value = token;
        });
        if (typeof window.jQuery !== 'undefined') {
            try {
                window.jQuery.ajaxSetup({
                    headers: { 'X-CSRFToken': token },
                });
            } catch (e) { /* ignore */ }
        }
    }

    function redirectToLogin() {
        if (redirecting) return;
        redirecting = true;
        var sep = loginUrl.indexOf('?') >= 0 ? '&' : '?';
        window.location.href = loginUrl + sep + 'session_expired=1';
    }

    function slashAlternate(url) {
        if (!url) return url;
        return url.charAt(url.length - 1) === '/' ? url.slice(0, -1) : (url + '/');
    }

    function readJson(response) {
        var contentType = (response.headers.get('content-type') || '').toLowerCase();
        if (contentType.indexOf('application/json') === -1) {
            return Promise.resolve(null);
        }
        return response.json().catch(function () { return null; });
    }

    function handleRefreshResponse(response, target, slashRetried) {
        // IIS/Django slash bounce: retry the other slash form once. Never logout.
        if (
            !slashRetried
            && (response.status === 301 || response.status === 308
                || response.type === 'opaqueredirect')
        ) {
            return refreshSession(slashAlternate(target), true);
        }
        return readJson(response).then(function (data) {
            if (data && data.session_expired) {
                redirectToLogin();
                return null;
            }
            if (data && data.success) {
                applyCsrfToken(data.csrf_token);
            }
            return null;
        });
    }

    function refreshSession(url, slashRetried) {
        if (redirecting) return Promise.resolve(null);
        if (refreshInFlight && !slashRetried) return Promise.resolve(null);
        refreshInFlight = true;
        var target = url || refreshUrl;
        return fetch(target, {
            method: 'GET',
            credentials: 'same-origin',
            redirect: 'manual',
            headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' },
        })
            .then(function (response) {
                return handleRefreshResponse(response, target, !!slashRetried);
            })
            .catch(function () { /* silent — retry on next interval */ })
            .then(function () {
                refreshInFlight = false;
            });
    }

    if (typeof window.jQuery !== 'undefined') {
        window.jQuery(document).ajaxError(function (_event, xhr) {
            if (xhr && xhr.status === 401) {
                var data = xhr.responseJSON;
                if (data && data.session_expired) {
                    redirectToLogin();
                }
            }
        });
    }

    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) refreshSession();
    });

    window.setInterval(function () { refreshSession(); }, intervalSec * 1000);
    window.setTimeout(function () { refreshSession(); }, 15000);
})();
