/* Cue Master Snooker Academy - shared UI behaviour */

(function () {
  'use strict';

  function initLucide() {
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      window.lucide.createIcons();
    }
  }

  function initNavigation() {
    const toggle = document.getElementById('navToggle');
    const links = document.getElementById('navLinks');
    if (toggle && links) {
      toggle.addEventListener('click', function () {
        const open = links.classList.toggle('open');
        toggle.setAttribute('aria-expanded', String(open));
      });
      links.querySelectorAll('a').forEach(function (a) {
        a.addEventListener('click', function () {
          links.classList.remove('open');
          toggle.setAttribute('aria-expanded', 'false');
        });
      });
    }
    const header = document.getElementById('siteHeader');
    if (header) {
      const onScroll = function () {
        header.classList.toggle('scrolled', window.scrollY > 30);
      };
      window.addEventListener('scroll', onScroll, { passive: true });
      onScroll();
    }
  }

  function initReveals() {
    const items = document.querySelectorAll('.reveal');
    if (!items.length) return;
    if (!('IntersectionObserver' in window)) {
      items.forEach(function (el) { el.classList.add('visible'); });
      return;
    }
    const observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('visible');
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12 });
    items.forEach(function (el) { observer.observe(el); });
  }

  function csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  }

  async function apiFetch(url, options) {
    options = options || {};
    options.headers = Object.assign({
      'X-CSRFToken': csrfToken(),
      'Accept': 'application/json'
    }, options.headers || {});
    if (options.body && !(options.body instanceof FormData) && typeof options.body === 'object') {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(options.body);
    }
    const response = await fetch(url, options);
    let data = {};
    try { data = await response.json(); } catch (_) { /* non-JSON response */ }
    if (!response.ok) {
      const err = new Error(data.error || 'Request failed. Please try again.');
      err.status = response.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function formatTime(hour) {
    const suffix = hour >= 12 ? 'PM' : 'AM';
    const h = hour % 12 || 12;
    return h + ':00 ' + suffix;
  }

  function formatSlot(hour) {
    return formatTime(hour) + ' – ' + formatTime(hour + 1);
  }

  function rupees(amount) {
    return '₹' + Number(amount || 0).toLocaleString('en-IN');
  }

  window.CMS = { apiFetch: apiFetch, csrfToken: csrfToken, formatTime: formatTime, formatSlot: formatSlot, rupees: rupees };

  document.addEventListener('DOMContentLoaded', function () {
    initNavigation();
    initReveals();
    initLucide();
    // Re-draw icons after async DOM updates triggered by booking/admin scripts.
    document.addEventListener('cms:domupdated', initLucide);
  });
})();
