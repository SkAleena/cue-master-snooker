/* Cue Master Snooker Academy - dashboard UI helpers */

(function () {
  'use strict';
  const { apiFetch, formatTime, rupees } = window.CMS || {};

  function initSidebar() {
    const btn = document.getElementById('dashSidebarToggle');
    const side = document.getElementById('dashSidebar');
    if (btn && side) {
      btn.addEventListener('click', () => side.classList.toggle('open'));
      document.addEventListener('click', e => {
        if (side.classList.contains('open') && !side.contains(e.target) && !btn.contains(e.target)) {
          side.classList.remove('open');
        }
      });
    }
  }

  function initBookingForm() {
    const C = window.CMS_ADMIN_FORM;
    if (!C || !apiFetch) return;
    const dateInput = document.getElementById('abDatePicker');
    const dateHidden = document.getElementById('abDate');
    const slotsGrid = document.getElementById('abSlotsGrid');
    const banner = document.getElementById('abDayBanner');
    const hidden = document.getElementById('abHoursInputs');
    const totalEl = document.getElementById('abTotal');
    const playerCount = document.getElementById('abPlayers');
    const playerInputs = document.getElementById('abPlayerInputs');
    const nameInput = document.getElementById('abName');
    const form = document.getElementById('adminBookingForm');

    let status = { slots: [] };
    let selected = C.existingHours.slice();

    function escapeHtml(s) {
      return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    function isOwnSlot(slot) {
      return C.mode === 'edit' && slot.booking_ref === C.editRef;
    }

    function renderSlots() {
      const closed = status.closed;
      banner.textContent = `${status.available !== undefined ? status.available : '?'} of 12 hours available · ${status.booked || 0} booked`;
      slotsGrid.innerHTML = status.slots.map(s => {
        const own = isOwnSlot(s);
        const sel = selected.includes(s.hour);
        let cls = 'slot-admin-card ';
        let meta = '';
        if (closed && !own) { cls += 'blocked'; meta = status.close_reason || 'Closed'; }
        else if (own) { cls += sel ? 'selected' : 'booked'; meta = 'This booking'; }
        else if (s.state === 'BLOCKED') { cls += 'blocked'; meta = s.reason || 'Blocked'; }
        else if (s.state === 'EXPIRED') { cls += 'blocked'; meta = 'Time has passed'; }
        else if (s.state === 'BOOKED') { cls += 'booked'; meta = s.customer_name || 'Booked'; }
        else if (sel) { cls += 'selected'; meta = 'SELECTED ✓'; }
        else { cls += 'available'; meta = 'Available'; }
        const disabled = (closed && !own) || (!own && s.state !== 'AVAILABLE');
        return `<button type="button" class="${cls}" data-hour="${s.hour}" ${disabled ? 'disabled' : ''}>
                  <span class="slot-time">${s.label}</span><span class="slot-meta">${escapeHtml(meta)}</span>
                </button>`;
      }).join('');
      slotsGrid.querySelectorAll('button[data-hour]').forEach(btn => {
        btn.addEventListener('click', () => toggleHour(Number(btn.dataset.hour)));
      });
      renderSelection();
    }

    function toggleHour(hour) {
      const sel = selected.slice();
      if (sel.includes(hour)) {
        const next = sel.filter(h => h !== hour);
        selected = (next.length && next[next.length - 1] - next[0] !== next.length - 1) ? [hour] : next;
      } else if (!sel.length) {
        selected = [hour];
      } else if (hour === sel[0] - 1 || hour === sel[sel.length - 1] + 1) {
        selected = [...sel, hour].sort((a, b) => a - b);
      } else {
        selected = [hour];
      }
      renderSelection();
      renderSlots();
    }

    function renderSelection() {
      hidden.innerHTML = selected.map(h => `<input type="hidden" name="hours" value="${h}">`).join('');
      totalEl.textContent = rupees(selected.length * C.rate);
    }

    function renderPlayers() {
      const count = Number(playerCount.value) || 1;
      const existing = [];
      playerInputs.querySelectorAll('input[name="player_names"]').forEach(i => existing.push(i.value));
      let html = '';
      for (let i = 0; i < count; i++) {
        const val = existing[i] !== undefined ? existing[i] : (C.initialNames[i] || (i === 0 ? C.primaryName || nameInput.value : ''));
        html += `<div class="player-row">
                   <span class="player-index">${i + 1}</span>
                   <input type="text" class="form-control" name="player_names" maxlength="120" required
                          placeholder="Player ${i + 1} full name" value="${escapeHtml(val)}">
                   <span style="font-size:.7rem;color:var(--muted)">${i === 0 ? 'Main' : ''}</span>
                 </div>`;
      }
      playerInputs.innerHTML = html;
    }

    async function loadDate(dateKey) {
      if (!dateKey) return;
      dateHidden.value = dateKey;
      try {
        status = await apiFetch(`${C.slotsApi}?date=${encodeURIComponent(dateKey)}`);
        // Ensure this booking's own still-valid slots remain visible in edit mode.
        if (C.mode === 'edit') {
          const ownSlots = status.slots.filter(s => s.booking_ref === C.editRef).map(s => s.hour);
          selected = selected.filter(h => ownSlots.includes(h));
        } else {
          selected = [];
        }
        renderSlots();
      } catch (err) {
        banner.textContent = err.message;
      }
    }

    dateInput.addEventListener('change', () => loadDate(dateInput.value));
    playerCount.addEventListener('change', renderPlayers);
    nameInput.addEventListener('input', () => {
      const first = playerInputs.querySelector('input[name="player_names"]');
      if (first && !first.value.trim()) first.value = nameInput.value;
    });
    form.addEventListener('submit', e => {
      if (!selected.length) {
        e.preventDefault();
        alert('Please select at least one available time slot.');
      }
    });

    renderPlayers();
    loadDate(dateHidden.value);
  }

  document.addEventListener('DOMContentLoaded', function () {
    initSidebar();
    initBookingForm();
    if (window.lucide) window.lucide.createIcons();
    document.addEventListener('cms:domupdated', () => { if (window.lucide) window.lucide.createIcons(); });
  });
})();
