/* Cue Master Snooker Academy - interactive booking wizard */

(function () {
  'use strict';
  const C = window.CMS_BOOKING;
  if (!C || !window.CMS) return;
  const { apiFetch, formatSlot, formatTime, rupees } = window.CMS;

  const state = {
    date: C.initialStatus.date,
    year: C.year,
    month: C.month,
    monthInfo: C.initialMonth,
    dayStatus: C.initialStatus,
    selected: [],
    numPlayers: 2
  };

  const el = {
    calGrid: document.getElementById('calendarGrid'),
    calTitle: document.getElementById('calTitle'),
    calPrev: document.getElementById('calPrev'),
    calNext: document.getElementById('calNext'),
    datePicker: document.getElementById('datePicker'),
    dateInput: document.getElementById('bookingDateInput'),
    slotsGrid: document.getElementById('slotsGrid'),
    dayBanner: document.getElementById('dayBanner'),
    hiddenHours: document.getElementById('selectedHoursInputs'),
    numPlayers: document.getElementById('numPlayers'),
    playerInputs: document.getElementById('playerInputs'),
    sumDate: document.getElementById('sumDate'),
    sumTime: document.getElementById('sumTime'),
    sumDuration: document.getElementById('sumDuration'),
    sumPlayers: document.getElementById('sumPlayers'),
    sumTotal: document.getElementById('sumTotal'),
    summaryAlert: document.getElementById('summaryAlert'),
    confirmBtn: document.getElementById('confirmBtn'),
    form: document.getElementById('bookingForm')
  };

  function pad(n) { return String(n).padStart(2, '0'); }
  function iso(y, m, d) { return `${y}-${pad(m)}-${pad(d)}`; }
  function niceDate(isoStr) {
    const [y, m, d] = isoStr.split('-').map(Number);
    return new Date(y, m - 1, d).toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' });
  }

  function renderCalendar() {
    const { year, month, monthInfo } = state;
    el.calTitle.textContent = new Date(year, month - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
    const firstWeekday = new Date(year, month - 1, 1).getDay(); // 0=Sun
    const daysInMonth = new Date(year, month, 0).getDate();
    const today = C.today;
    const [ty, tm] = today.split('-').map(Number);
    const canGoPrev = year > ty || (year === ty && month > tm);
    el.calPrev.disabled = !canGoPrev;
    el.calPrev.style.opacity = canGoPrev ? '1' : '.3';

    const dows = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
    let html = dows.map(d => `<div class="calendar-dow">${d}</div>`).join('');
    for (let i = 0; i < firstWeekday; i++) html += '<div></div>';
    for (let d = 1; d <= daysInMonth; d++) {
      const key = iso(year, month, d);
      const past = key < today;
      const booked = monthInfo.booked[key] || 0;
      const blocked = monthInfo.blocked[key] || 0;
      const expiredToday = key === today ? (monthInfo.expired_today || 0) : 0;
      const full = blocked > 0 || booked + expiredToday >= 12;
      const selected = key === state.date;
      const classes = ['calendar-day'];
      if (selected) classes.push('selected');
      if (key === today) classes.push('today');
      if (full && !past) classes.push('fully-booked');
      html += `<button type="button" class="${classes.join(' ')}" data-date="${key}"
                ${past ? 'disabled' : ''} style="${past ? '' : 'position:relative'}"
                title="${past ? 'Past date' : blocked ? 'Club closed' : booked + '/12 hours booked'}">${d}</button>`;
    }
    el.calGrid.innerHTML = html;
    el.calGrid.querySelectorAll('button[data-date]').forEach(btn => {
      btn.addEventListener('click', () => selectDate(btn.dataset.date));
    });
    document.dispatchEvent(new Event('cms:domupdated'));
  }

  async function changeMonth(delta) {
    let y = state.year, m = state.month + delta;
    if (m < 1) { m = 12; y -= 1; }
    if (m > 12) { m = 1; y += 1; }
    const [ty, tm] = C.today.split('-').map(Number);
    if (y < ty || (y === ty && m < tm)) return;
    try {
      const data = await apiFetch(`${C.endpoints.calendar}?year=${y}&month=${m}`);
      state.year = y; state.month = m; state.monthInfo = data;
      renderCalendar();
    } catch (err) { showSummaryAlert(err.message, 'danger'); }
  }

  function renderSlots() {
    const status = state.dayStatus;
    const hasClosed = status.closed;
    el.dayBanner.innerHTML = hasClosed
      ? `<div class="alert alert-warning">The club is closed on ${niceDate(status.date)}: ${escapeHtml(status.close_reason || '')}</div>`
      : `<div class="alert alert-info" style="padding:.55rem .9rem;margin-bottom:.9rem">
           ${status.available} of 12 hours available · ${status.booked} booked${status.blocked ? ' · ' + status.blocked + ' blocked' : ''}
         </div>`;

    el.slotsGrid.innerHTML = status.slots.map(s => {
      const isSelected = state.selected.includes(s.hour);
      let cls = 'slot-btn';
      let label = 'AVAILABLE';
      if (hasClosed || s.state === 'BLOCKED' || s.state === 'EXPIRED') {
        cls += ' blocked'; label = s.state === 'EXPIRED' ? 'PASSED' : 'BLOCKED';
      }
      else if (isSelected) { cls += ' selected'; label = 'SELECTED ✓'; }
      else if (s.state === 'BOOKED') { cls += ' booked'; label = 'BOOKED'; }
      const disabled = (cls.includes('blocked') || s.state === 'BOOKED') ? 'disabled' : '';
      const title = s.reason ? ` title="${escapeHtml(s.reason)}"` : '';
      return `<button type="button" class="${cls}" data-hour="${s.hour}" ${disabled} ${title}>
                <span class="slot-time">${s.label}</span>
                <span class="slot-status">${label}</span>
              </button>`;
    }).join('');

    el.slotsGrid.querySelectorAll('button[data-hour]').forEach(btn => {
      btn.addEventListener('click', () => onSlotClick(Number(btn.dataset.hour)));
    });
    document.dispatchEvent(new Event('cms:domupdated'));
  }

  function onSlotClick(hour) {
    const slot = state.dayStatus.slots.find(s => s.hour === hour);
    if (!slot) return;
    if (slot.state === 'BLOCKED' || slot.state === 'EXPIRED' || slot.state === 'BOOKED' || state.dayStatus.closed) return;

    const sel = state.selected.slice();
    if (sel.includes(hour)) {
      const next = sel.filter(h => h !== hour);
      // Keep selection contiguous; split selection resets to clicked adjacent side.
      if (next.length && next[next.length - 1] - next[0] !== next.length - 1) {
        state.selected = [hour];
      } else {
        state.selected = next;
      }
    } else if (!sel.length) {
      state.selected = [hour];
    } else if (hour === sel[0] - 1 || hour === sel[sel.length - 1] + 1) {
      state.selected = [...sel, hour].sort((a, b) => a - b);
    } else {
      state.selected = [hour];
    }
    updateBookingUI();
  }

  function renderPlayerInputs() {
    const count = state.numPlayers;
    const existing = {};
    el.playerInputs.querySelectorAll('input[name="player_names"]').forEach((inp, i) => { existing[i] = inp.value; });
    const saved = C.formValues && C.formValues.player_names ? C.formValues.player_names : [];
    let html = '';
    for (let i = 0; i < count; i++) {
      const value = existing[i] !== undefined ? existing[i] : (saved[i] || '');
      html += `<div class="player-row">
                 <span class="player-index">${i + 1}</span>
                 <input type="text" class="form-control" name="player_names" placeholder="Player ${i + 1} full name"
                        maxlength="120" value="${escapeAttr(value)}" required>
                 <span></span>
               </div>`;
    }
    el.playerInputs.innerHTML = html;
    el.playerInputs.querySelectorAll('input').forEach(inp => {
      inp.addEventListener('input', updateSummary);
    });
    updateSummary();
  }

  function escapeHtml(s) {
    return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function escapeAttr(s) { return escapeHtml(s); }

  function showSummaryAlert(message, type) {
    el.summaryAlert.innerHTML = message
      ? `<div class="alert alert-${type || 'danger'}" style="margin-bottom:.9rem">${escapeHtml(message)}</div>`
      : '';
  }

  function updateSummary() {
    const selected = state.selected;
    const dateLabel = niceDate(state.date);
    el.sumDate.textContent = dateLabel;
    if (selected.length) {
      const start = selected[0], end = selected[selected.length - 1] + 1;
      el.sumTime.textContent = `${formatTime(start)} – ${formatTime(end)}`;
      el.sumDuration.textContent = `${selected.length} ${selected.length === 1 ? 'hour' : 'hours'}`;
      el.sumTotal.textContent = rupees(selected.length * C.rate);
    } else {
      el.sumTime.textContent = 'No slots selected';
      el.sumDuration.textContent = '—';
      el.sumTotal.textContent = '₹0';
    }
    const names = Array.from(el.playerInputs.querySelectorAll('input[name="player_names"]'))
      .map(i => i.value.trim()).filter(Boolean);
    el.sumPlayers.textContent = `${state.numPlayers} ${state.numPlayers === 1 ? 'player' : 'players'}` +
      (names.length ? ` · ${names.join(', ')}` : '');

    el.hiddenHours.innerHTML = selected.map(h => `<input type="hidden" name="hours" value="${h}">`).join('');
    const playersOk = names.length === state.numPlayers && names.every(n => n.length >= 2);
    el.confirmBtn.disabled = !(selected.length && playersOk);
  }

  function updateBookingUI() {
    renderSlots();
    updateSummary();
  }

  async function selectDate(dateKey) {
    if (!dateKey || dateKey < C.today) return;
    try {
      const data = await apiFetch(`${C.endpoints.slots}?date=${dateKey}`);
      const [y, m] = dateKey.split('-').map(Number);
      if (y !== state.year || m !== state.month) {
        const cal = await apiFetch(`${C.endpoints.calendar}?year=${y}&month=${m}`);
        state.year = y; state.month = m; state.monthInfo = cal;
      }
      state.date = dateKey;
      state.dayStatus = data;
      state.selected = [];
      el.dateInput.value = dateKey;
      el.datePicker.value = dateKey;
      showSummaryAlert('');
      renderCalendar();
      updateBookingUI();
    } catch (err) { showSummaryAlert(err.message, 'danger'); }
  }

  // Wire events
  el.calPrev.addEventListener('click', () => changeMonth(-1));
  el.calNext.addEventListener('click', () => changeMonth(1));
  el.datePicker.addEventListener('change', () => selectDate(el.datePicker.value));
  el.numPlayers.addEventListener('change', () => { state.numPlayers = Number(el.numPlayers.value); renderPlayerInputs(); });
  el.form.addEventListener('submit', e => {
    updateSummary();
    if (el.confirmBtn.disabled) {
      e.preventDefault();
      showSummaryAlert('Please select available slot(s) and complete all required customer and player details.', 'warning');
    }
  });
  // Initial render
  if (C.preselectHour !== null) {
    const s = state.dayStatus.slots.find(x => x.hour === C.preselectHour);
    if (s && s.state === 'AVAILABLE' && !state.dayStatus.closed) state.selected = [C.preselectHour];
  }
  if (C.formValues && C.formValues.hours) {
    const hrs = (Array.isArray(C.formValues.hours) ? C.formValues.hours : [C.formValues.hours]).map(Number);
    state.selected = hrs.filter(h => {
      const s = state.dayStatus.slots.find(x => x.hour === h);
      return s && s.state === 'AVAILABLE';
    });
  }
  if (C.formValues && C.formValues.player_names) {
    const arr = Array.isArray(C.formValues.player_names) ? C.formValues.player_names : [C.formValues.player_names];
    state.numPlayers = Math.min(C.maxPlayers, Math.max(1, arr.length));
    el.numPlayers.value = String(state.numPlayers);
  }
  renderCalendar();
  updateBookingUI();
  renderPlayerInputs();
})();
