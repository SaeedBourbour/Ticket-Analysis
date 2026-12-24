/**
 * Service Delivery — Shamsi date field (day/month/year) with copy/paste support.
 * Exposed as window.ServiceDeliveryDate for service_delivery.html.
 */
(function (global, $) {
    'use strict';

    if (!$) {
        return;
    }

    var SDD = {
        defaultJalali: ''
    };

    function pad2(n) {
        n = parseInt(n, 10);
        return (isNaN(n) ? '00' : (n < 10 ? '0' : '') + n);
    }

    function normalizePersianDigits(str) {
        return String(str || '').replace(/[۰-۹]/g, function (ch) {
            return String('۰۱۲۳۴۵۶۷۸۹'.indexOf(ch));
        });
    }

    function toJalaali(gy, gm, gd) {
        var g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
        var jy = (gy <= 1600) ? 0 : 979;
        gy -= (gy <= 1600) ? 621 : 1600;
        var gy2 = (gm > 2) ? (gy + 1) : gy;
        var days = (365 * gy) + (parseInt((gy2 + 3) / 4, 10)) - (parseInt((gy2 + 99) / 100, 10)) +
            (parseInt((gy2 + 399) / 400, 10)) - 80 + gd + g_d_m[gm - 1];
        jy += 33 * (parseInt(days / 12053, 10));
        days %= 12053;
        jy += 4 * (parseInt(days / 1461, 10));
        days %= 1461;
        jy += parseInt((days - 1) / 365, 10);
        if (days > 365) days = (days - 1) % 365;
        var jm = (days < 186) ? 1 + parseInt(days / 31, 10) : 7 + parseInt((days - 186) / 30, 10);
        var jd = 1 + ((days < 186) ? (days % 31) : ((days - 186) % 30));
        return { jy: jy, jm: jm, jd: jd };
    }

    function toGregorian(jy, jm, jd) {
        jy = parseInt(jy, 10);
        jm = parseInt(jm, 10);
        jd = parseInt(jd, 10);
        var jy2 = (jy > 979) ? jy - 979 : jy;
        var days = (365 * jy2) + ((parseInt(jy2 / 33, 10)) * 8) + (parseInt(((jy2 % 33) + 3) / 4, 10)) +
            78 + jd + ((jm < 7) ? (jm - 1) * 31 : ((jm - 7) * 30) + 186);
        var gy = 1600 + 400 * (parseInt(days / 146097, 10));
        days %= 146097;
        if (days > 36524) {
            gy += 100 * (parseInt(--days / 36524, 10));
            days %= 36524;
            if (days >= 365) days++;
        }
        gy += 4 * (parseInt(days / 1461, 10));
        days %= 1461;
        gy += parseInt((days - 1) / 365, 10);
        if (days > 365) days = (days - 1) % 365;
        var gd = days + 1;
        var sal_a = [0, 31, ((gy % 4 === 0 && gy % 100 !== 0) || (gy % 400 === 0)) ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
        var gm = 0;
        for (; gm < 13 && gd > sal_a[gm]; gm++) gd -= sal_a[gm];
        return { gy: gy, gm: gm, jd: gd };
    }

    function isJalaliYear(y) {
        return y >= 1300 && y <= 1500;
    }

    function isGregorianYear(y) {
        return y >= 1900 && y <= 2100;
    }

    function jalaliPartsToIso(jy, jm, jd) {
        if (jm < 1 || jm > 12 || jd < 1 || jd > 31) return '';
        var g = toGregorian(jy, jm, jd);
        return g.gy + '-' + pad2(g.gm) + '-' + pad2(g.jd);
    }

    function formatIsoToJalaliDmy(iso) {
        var m = String(iso || '').trim().match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
        if (!m) return '';
        var j = toJalaali(parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10));
        return pad2(j.jd) + '/' + pad2(j.jm) + '/' + j.jy;
    }

    SDD.parseToIso = function (str) {
        str = normalizePersianDigits(String(str || '').trim().replace(/\u200c|\u200f/g, ''));
        if (!str) return '';
        var m = str.match(/^(\d{4})[-\/\.](\d{1,2})[-\/\.](\d{1,2})/);
        if (m) {
            var y = parseInt(m[1], 10), mo = parseInt(m[2], 10), d = parseInt(m[3], 10);
            if (isJalaliYear(y)) return jalaliPartsToIso(y, mo, d);
            if (isGregorianYear(y)) return y + '-' + pad2(mo) + '-' + pad2(d);
        }
        m = str.match(/^(\d{1,2})[-\/\.](\d{1,2})[-\/\.](\d{4})/);
        if (m) {
            var a = parseInt(m[1], 10), b = parseInt(m[2], 10), y2 = parseInt(m[3], 10);
            var day, month;
            if (a > 12) { day = a; month = b; }
            else if (b > 12) { day = b; month = a; }
            else { day = a; month = b; }
            if (isJalaliYear(y2)) return jalaliPartsToIso(y2, month, day);
            if (isGregorianYear(y2)) return y2 + '-' + pad2(month) + '-' + pad2(day);
        }
        return '';
    };

    SDD.isValid = function (raw) {
        var val = raw;
        if (val === undefined || val === null) {
            val = ($('#deliveryDate').val() || '').trim();
        }
        return !!SDD.parseToIso(val);
    };

    SDD.normalize = function ($el) {
        if (!$el || !$el.length) return '';
        var iso = SDD.parseToIso($el.val());
        if (iso) $el.val(formatIsoToJalaliDmy(iso));
        return iso;
    };

    SDD.getSubmitValue = function () {
        SDD.normalize($('#deliveryDate'));
        return ($('#deliveryDate').val() || '').trim();
    };

    SDD.setDefault = function () {
        var $date = $('#deliveryDate');
        if (!$date.length || ($date.val() || '').trim()) return;
        if (SDD.defaultJalali) {
            $date.val(SDD.defaultJalali);
            return;
        }
        var parts = (typeof global.getAppServerDateParts === 'function') ? global.getAppServerDateParts() : null;
        if (parts) {
            $date.val(formatIsoToJalaliDmy(parts.y + '-' + parts.m + '-' + parts.d));
        }
    };

    SDD.bind = function () {
        var $wrap = $('#deliveryDateWrap');
        if (!$wrap.length || $wrap.data('dateBound')) return;
        $wrap.data('dateBound', true);
        var $text = $('#deliveryDate');

        $('#deliveryDateTodayBtn').on('click.sdDate', function () {
            if (SDD.defaultJalali) {
                $text.val(SDD.defaultJalali).trigger('change');
                return;
            }
            var parts = (typeof global.getAppServerDateParts === 'function') ? global.getAppServerDateParts() : null;
            if (parts) {
                $text.val(formatIsoToJalaliDmy(parts.y + '-' + parts.m + '-' + parts.d)).trigger('change');
            }
        });

        $text.on('paste.sdDate', function (e) {
            var dt = (e.originalEvent && e.originalEvent.clipboardData)
                ? e.originalEvent.clipboardData.getData('text') : '';
            var iso = SDD.parseToIso(dt);
            if (iso) {
                e.preventDefault();
                $text.val(formatIsoToJalaliDmy(iso)).trigger('change');
            }
        }).on('blur.sdDate', function () {
            SDD.normalize($text);
        }).on('input.sdDate', function () {
            var v = normalizePersianDigits(($text.val() || '').trim());
            if (v !== ($text.val() || '')) $text.val(v);
        });
    };

    SDD.init = function (opts) {
        opts = opts || {};
        SDD.defaultJalali = (opts.defaultJalali || '').trim();
        SDD.bind();
        SDD.setDefault();
    };

    global.ServiceDeliveryDate = SDD;
}(window, window.jQuery));
