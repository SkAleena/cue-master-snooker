/* Cue Master Snooker Academy - Push notification registration */

(function () {
  'use strict';

  const C = window.PUSH_CONFIG || {};
  const subscribeUrl = C.subscribeUrl || '/owner/push/subscribe';
  const vapidPublicKey = C.vapidPublicKey || '';
  const pushEnabled = C.pushEnabled === true;
  const vapidAvailable = C.vapidAvailable === true;

  const btn = document.getElementById('enablePushBtn');
  const status = document.getElementById('pushStatus');

  if (!btn) return; // Not on push page

  // If push not enabled at all, hide button.
  if (!pushEnabled || !vapidAvailable) {
    btn.style.display = 'none';
    return;
  }

  // Check for an existing subscription.
  let registration = null;

  async function init() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
      btn.disabled = true;
      btn.textContent = 'Push not supported in this browser';
      return;
    }

    try {
      registration = await navigator.serviceWorker.register('/static/service-worker.js', {
        scope: '/',
      });
    } catch (err) {
      console.error('Service worker registration failed:', err);
      btn.disabled = true;
      btn.textContent = 'Service worker failed';
      return;
    }

    const existing = await registration.pushManager.getSubscription();
    if (existing) {
      btn.disabled = true;
      btn.textContent = 'Notifications enabled';
      btn.classList.add('btn-outline-gold');
      btn.classList.remove('btn-gold');
      showStatus('Notifications are already enabled on this device.', 'success');
    }
  }

  function urlBase64ToUint8Array(base64String) {
    const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding)
      .replace(/-/g, '+')
      .replace(/_/g, '/');
    const raw = window.atob(base64);
    const output = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; ++i) {
      output[i] = raw.charCodeAt(i);
    }
    return output;
  }

  async function subscribe() {
    if (!registration) return;
    btn.disabled = true;
    btn.textContent = 'Subscribing...';

    try {
      const subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(vapidPublicKey),
      });

      const resp = await fetch(subscribeUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content || '',
        },
        body: JSON.stringify({
          endpoint: subscription.endpoint,
          p256dh: btoa(
            String.fromCharCode.apply(null, new Uint8Array(subscription.getKey('p256dh')))
          ),
          auth: btoa(
            String.fromCharCode.apply(null, new Uint8Array(subscription.getKey('auth')))
          ),
          deviceName: navigator.userAgent.includes('Mobile') ? 'Mobile Device' : 'Desktop Device',
        }),
      });

      if (resp.ok) {
        btn.disabled = true;
        btn.textContent = 'Notifications enabled';
        btn.classList.add('btn-outline-gold');
        btn.classList.remove('btn-gold');
        showStatus('Push notifications enabled on this device.', 'success');
      } else {
        const err = await resp.json();
        showStatus('Failed to save subscription: ' + (err.error || 'unknown error'), 'danger');
        btn.disabled = false;
        btn.textContent = 'Enable Notifications on This Device';
      }
    } catch (err) {
      console.error('Push subscribe failed:', err);
      showStatus('Subscription failed: ' + err.message, 'danger');
      btn.disabled = false;
      btn.textContent = 'Enable Notifications on This Device';
    }
  }

  function showStatus(message, type) {
    if (!status) return;
    status.textContent = message;
    status.className = 'alert alert-' + type;
    status.style.display = 'block';
    setTimeout(() => { status.style.display = 'none'; }, 5000);
  }

  btn.addEventListener('click', (e) => {
    e.preventDefault();
    subscribe();
  });

  init();
})();
