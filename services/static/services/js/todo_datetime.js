/**
 * Todo List datetime picker — Firefox-safe (date + time) with Gregorian/Jalali toggle.
 * Usage:
 *   TodoDateTime.mount(containerEl, { name: 'scheduled_start', valueIso: '...' });
 *   TodoDateTime.setValue(containerEl, iso);
 *   TodoDateTime.getValue(containerEl) -> 'YYYY-MM-DDTHH:mm' or ''
 */
(function (global) {
  'use strict';

  var J_MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند'];
  var G_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  var WEEKDAYS = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'];

  function pad2(n) {
    n = parseInt(n, 10);
    return (isNaN(n) ? '00' : (n < 10 ? '0' : '') + n);
  }

  function normalizeDigits(str) {
    return String(str || '').replace(/[۰-۹٠-٩]/g, function (ch) {
      var i = '۰۱۲۳۴۵۶۷۸۹'.indexOf(ch);
      if (i >= 0) return String(i);
      i = '٠١٢٣٤٥٦٧٨٩'.indexOf(ch);
      return i >= 0 ? String(i) : ch;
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
    jy = parseInt(jy, 10); jm = parseInt(jm, 10); jd = parseInt(jd, 10);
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
    return { gy: gy, gm: gm, gd: gd };
  }

  function jMonthLength(jy, jm) {
    if (jm <= 6) return 31;
    if (jm <= 11) return 30;
    // Esfand leap: cycle of 33 years
    var cy = jy - 979;
    var leap = (((cy % 33) % 4) === 1);
    return leap ? 30 : 29;
  }

  function gMonthLength(y, m) {
    return [0, 31, ((y % 4 === 0 && y % 100 !== 0) || (y % 400 === 0)) ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m];
  }

  function parseIsoLocal(iso) {
    var s = String(iso || '').trim();
    if (!s) return null;
    var m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2}))?/);
    if (m) {
      return {
        y: +m[1], mo: +m[2], d: +m[3],
        h: m[4] != null ? +m[4] : 0,
        mi: m[5] != null ? +m[5] : 0,
      };
    }
    var dt = new Date(s);
    if (Number.isNaN(dt.getTime())) return null;
    return {
      y: dt.getFullYear(), mo: dt.getMonth() + 1, d: dt.getDate(),
      h: dt.getHours(), mi: dt.getMinutes(),
    };
  }

  function toIsoLocal(parts) {
    if (!parts) return '';
    return parts.y + '-' + pad2(parts.mo) + '-' + pad2(parts.d) +
      'T' + pad2(parts.h) + ':' + pad2(parts.mi);
  }

  function formatDisplayDate(parts, calendar) {
    if (!parts) return '';
    if (calendar === 'jalali') {
      var j = toJalaali(parts.y, parts.mo, parts.d);
      return pad2(j.jd) + '/' + pad2(j.jm) + '/' + j.jy;
    }
    return pad2(parts.d) + '/' + pad2(parts.mo) + '/' + parts.y;
  }

  function parseDisplayDate(str, calendar) {
    str = normalizeDigits(String(str || '').trim());
    if (!str) return null;
    var m = str.match(/^(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{4})$/);
    if (!m) {
      m = str.match(/^(\d{4})[\/\-.](\d{1,2})[\/\-.](\d{1,2})$/);
      if (!m) return null;
      if (calendar === 'jalali' || (+m[1] >= 1300 && +m[1] <= 1500)) {
        var g0 = toGregorian(+m[1], +m[2], +m[3]);
        return { y: g0.gy, mo: g0.gm, d: g0.gd };
      }
      return { y: +m[1], mo: +m[2], d: +m[3] };
    }
    var d = +m[1], mo = +m[2], y = +m[3];
    if (calendar === 'jalali' || (y >= 1300 && y <= 1500)) {
      var g = toGregorian(y, mo, d);
      return { y: g.gy, mo: g.gm, d: g.gd };
    }
    return { y: y, mo: mo, d: d };
  }

  function syncFromControls(root) {
    var cal = root.dataset.calendar || 'gregorian';
    var dateIn = root.querySelector('.tdt-date');
    var timeIn = root.querySelector('.tdt-time');
    var hidden = root.querySelector('input[type="hidden"]');
    var dateParts = parseDisplayDate(dateIn.value, cal);
    var timeRaw = String(timeIn.value || '').trim();
    var hm = timeRaw.match(/^(\d{1,2}):(\d{2})$/);
    if (!dateParts) {
      hidden.value = '';
      return '';
    }
    // If time empty, keep previous time from hidden or default 09:00
    var h = 9, mi = 0;
    if (hm) {
      h = Math.min(23, Math.max(0, +hm[1]));
      mi = Math.min(59, Math.max(0, +hm[2]));
    } else {
      var prev = parseIsoLocal(hidden.value);
      if (prev) { h = prev.h; mi = prev.mi; }
      timeIn.value = pad2(h) + ':' + pad2(mi);
    }
    var parts = { y: dateParts.y, mo: dateParts.mo, d: dateParts.d, h: h, mi: mi };
    hidden.value = toIsoLocal(parts);
    return hidden.value;
  }

  function applyValue(root, iso) {
    var cal = root.dataset.calendar || 'gregorian';
    var parts = parseIsoLocal(iso);
    var dateIn = root.querySelector('.tdt-date');
    var timeIn = root.querySelector('.tdt-time');
    var hidden = root.querySelector('input[type="hidden"]');
    if (!parts) {
      dateIn.value = '';
      timeIn.value = '';
      hidden.value = '';
      return;
    }
    dateIn.value = formatDisplayDate(parts, cal);
    timeIn.value = pad2(parts.h) + ':' + pad2(parts.mi);
    hidden.value = toIsoLocal(parts);
  }

  function closeAllPopups(except) {
    document.querySelectorAll('.tdt-popup.open').forEach(function (p) {
      if (p !== except) p.classList.remove('open');
    });
  }

  function renderCalendar(root) {
    var cal = root.dataset.calendar || 'gregorian';
    var popup = root.querySelector('.tdt-popup');
    var viewY = +root.dataset.viewY;
    var viewM = +root.dataset.viewM;
    var selected = parseIsoLocal(root.querySelector('input[type="hidden"]').value);
    var titleEl = popup.querySelector('.tdt-pop-title');
    var grid = popup.querySelector('.tdt-pop-grid');

    if (cal === 'jalali') {
      titleEl.textContent = J_MONTHS[viewM - 1] + ' ' + viewY;
    } else {
      titleEl.textContent = G_MONTHS[viewM - 1] + ' ' + viewY;
    }

    var html = '';
    WEEKDAYS.forEach(function (w) { html += '<span class="tdt-wd">' + w + '</span>'; });

    var firstDow, daysInMonth, dayToGreg;
    if (cal === 'jalali') {
      var gFirst = toGregorian(viewY, viewM, 1);
      firstDow = new Date(gFirst.gy, gFirst.gm - 1, gFirst.gd).getDay();
      daysInMonth = jMonthLength(viewY, viewM);
      dayToGreg = function (jd) {
        var g = toGregorian(viewY, viewM, jd);
        return { y: g.gy, mo: g.gm, d: g.gd };
      };
    } else {
      firstDow = new Date(viewY, viewM - 1, 1).getDay();
      daysInMonth = gMonthLength(viewY, viewM);
      dayToGreg = function (jd) { return { y: viewY, mo: viewM, d: jd }; };
    }

    for (var i = 0; i < firstDow; i++) html += '<span class="tdt-day empty"></span>';
    for (var d = 1; d <= daysInMonth; d++) {
      var g = dayToGreg(d);
      var sel = selected && selected.y === g.y && selected.mo === g.mo && selected.d === g.d;
      html += '<button type="button" class="tdt-day' + (sel ? ' selected' : '') + '" data-y="' + g.y +
        '" data-mo="' + g.mo + '" data-d="' + g.d + '">' + d + '</button>';
    }
    grid.innerHTML = html;
  }

  function openPopup(root) {
    var popup = root.querySelector('.tdt-popup');
    var cal = root.dataset.calendar || 'gregorian';
    var parts = parseIsoLocal(root.querySelector('input[type="hidden"]').value) ||
      parseDisplayDate(root.querySelector('.tdt-date').value, cal);
    var now = new Date();
    if (parts) {
      if (cal === 'jalali') {
        var j = toJalaali(parts.y, parts.mo, parts.d);
        root.dataset.viewY = String(j.jy);
        root.dataset.viewM = String(j.jm);
      } else {
        root.dataset.viewY = String(parts.y);
        root.dataset.viewM = String(parts.mo);
      }
    } else if (cal === 'jalali') {
      var jj = toJalaali(now.getFullYear(), now.getMonth() + 1, now.getDate());
      root.dataset.viewY = String(jj.jy);
      root.dataset.viewM = String(jj.jm);
    } else {
      root.dataset.viewY = String(now.getFullYear());
      root.dataset.viewM = String(now.getMonth() + 1);
    }
    renderCalendar(root);
    closeAllPopups(popup);
    popup.classList.add('open');
  }

  function shiftMonth(root, delta) {
    var cal = root.dataset.calendar || 'gregorian';
    var y = +root.dataset.viewY;
    var m = +root.dataset.viewM + delta;
    if (cal === 'jalali') {
      while (m < 1) { m += 12; y -= 1; }
      while (m > 12) { m -= 12; y += 1; }
    } else {
      while (m < 1) { m += 12; y -= 1; }
      while (m > 12) { m -= 12; y += 1; }
    }
    root.dataset.viewY = String(y);
    root.dataset.viewM = String(m);
    renderCalendar(root);
  }

  function mount(container, opts) {
    opts = opts || {};
    var name = opts.name || 'datetime';
    var id = opts.id || name;
    var calendar = opts.calendar || localStorage.getItem('todo_calendar_mode') || 'gregorian';
    var required = !!opts.required;
    container.classList.add('tdt-wrap');
    container.dataset.calendar = calendar;
    container.innerHTML =
      '<div class="tdt-row">' +
        '<div class="tdt-date-wrap">' +
          '<input type="text" class="form-control tdt-date" autocomplete="off" ' +
            'placeholder="' + (calendar === 'jalali' ? 'DD/MM/YYYY شمسی' : 'DD/MM/YYYY') + '" ' +
            'aria-label="Date">' +
          '<button type="button" class="btn btn-outline-secondary tdt-cal-btn" title="Open calendar" aria-label="Calendar">📅</button>' +
          '<div class="tdt-popup" role="dialog" aria-label="Calendar">' +
            '<div class="tdt-pop-nav">' +
              '<button type="button" class="tdt-prev" aria-label="Previous month">‹</button>' +
              '<span class="tdt-pop-title"></span>' +
              '<button type="button" class="tdt-next" aria-label="Next month">›</button>' +
            '</div>' +
            '<div class="tdt-pop-grid"></div>' +
            '<div class="tdt-pop-foot"><button type="button" class="btn btn-sm btn-link tdt-clear">Clear</button></div>' +
          '</div>' +
        '</div>' +
        '<input type="time" class="form-control tdt-time" step="60" aria-label="Time">' +
        '<button type="button" class="btn btn-outline-secondary tdt-cal-toggle" title="Gregorian / Jalali">ج/G</button>' +
      '</div>' +
      '<input type="hidden" name="' + name + '" id="' + id + '" value=""' + (required ? ' required' : '') + '>' +
      '<div class="form-text tdt-hint"></div>';

    var dateIn = container.querySelector('.tdt-date');
    var timeIn = container.querySelector('.tdt-time');
    var toggle = container.querySelector('.tdt-cal-toggle');
    var calBtn = container.querySelector('.tdt-cal-btn');
    var popup = container.querySelector('.tdt-popup');

    function refreshHint() {
      var cal = container.dataset.calendar;
      dateIn.placeholder = cal === 'jalali' ? 'DD/MM/YYYY شمسی' : 'DD/MM/YYYY';
      container.querySelector('.tdt-hint').textContent = cal === 'jalali'
        ? 'تقویم شمسی + ساعت (سازگار با Firefox) — دکمه ج/G برای میلادی'
        : 'Date + time (Firefox-safe). Toggle ج/G for Jalali.';
      toggle.classList.toggle('active', cal === 'jalali');
    }

    ['input', 'change', 'blur'].forEach(function (ev) {
      dateIn.addEventListener(ev, function () { syncFromControls(container); });
      timeIn.addEventListener(ev, function () { syncFromControls(container); });
    });

    toggle.addEventListener('click', function () {
      var iso = syncFromControls(container) || container.querySelector('input[type="hidden"]').value;
      container.dataset.calendar = container.dataset.calendar === 'jalali' ? 'gregorian' : 'jalali';
      try { localStorage.setItem('todo_calendar_mode', container.dataset.calendar); } catch (e) {}
      refreshHint();
      applyValue(container, iso);
      if (popup.classList.contains('open')) openPopup(container);
    });

    calBtn.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (popup.classList.contains('open')) popup.classList.remove('open');
      else openPopup(container);
    });

    container.querySelector('.tdt-prev').addEventListener('click', function (e) {
      e.preventDefault(); shiftMonth(container, -1);
    });
    container.querySelector('.tdt-next').addEventListener('click', function (e) {
      e.preventDefault(); shiftMonth(container, 1);
    });
    container.querySelector('.tdt-clear').addEventListener('click', function () {
      applyValue(container, '');
      popup.classList.remove('open');
    });

    popup.addEventListener('click', function (e) {
      var btn = e.target.closest('.tdt-day:not(.empty)');
      if (!btn) return;
      var prev = parseIsoLocal(container.querySelector('input[type="hidden"]').value);
      var h = prev ? prev.h : 9;
      var mi = prev ? prev.mi : 0;
      if (!String(timeIn.value || '').trim()) {
        timeIn.value = pad2(h) + ':' + pad2(mi);
      } else {
        var hm = String(timeIn.value).match(/^(\d{1,2}):(\d{2})$/);
        if (hm) { h = +hm[1]; mi = +hm[2]; }
      }
      applyValue(container, toIsoLocal({
        y: +btn.dataset.y, mo: +btn.dataset.mo, d: +btn.dataset.d, h: h, mi: mi,
      }));
      popup.classList.remove('open');
    });

    refreshHint();
    if (opts.valueIso) applyValue(container, opts.valueIso);
    return container;
  }

  document.addEventListener('click', function (e) {
    if (!e.target.closest('.tdt-wrap')) closeAllPopups(null);
  });

  global.TodoDateTime = {
    mount: mount,
    setValue: applyValue,
    getValue: function (root) {
      return syncFromControls(root) || (root.querySelector('input[type="hidden"]') || {}).value || '';
    },
    toLocalInput: function (iso) {
      var p = parseIsoLocal(iso);
      return p ? toIsoLocal(p) : '';
    },
  };
})(window);
