/**
 * Brightfield Academy — Global HTMX 4, Progress Bar, and Bootstrap Toast Utilities
 */
(() => {
  'use strict';

  const progressRoot = document.getElementById('sh-progress');
  const progressBar = progressRoot ? progressRoot.querySelector('.sh-progress-bar') : null;
  let inFlight = 0;
  let trickleTimer = null;
  let currentWidth = 0;

  function setProgressWidth(pct) {
    currentWidth = pct;
    if (progressBar) {
      progressBar.style.width = `${pct}%`;
    }
  }

  const progress = {
    start() {
      inFlight += 1;
      if (!progressRoot || !progressBar) return;

      if (inFlight === 1) {
        progressRoot.classList.add('is-active');
        setProgressWidth(15);
        clearInterval(trickleTimer);
        trickleTimer = setInterval(() => {
          if (currentWidth < 90) {
            const step = Math.max(1, (90 - currentWidth) * 0.14);
            setProgressWidth(Math.min(90, currentWidth + step));
          }
        }, 260);
      }
    },

    done() {
      inFlight = Math.max(0, inFlight - 1);
      if (inFlight > 0 || !progressRoot || !progressBar) return;

      clearInterval(trickleTimer);
      trickleTimer = null;
      setProgressWidth(100);
      setTimeout(() => {
        if (inFlight === 0) {
          progressRoot.classList.remove('is-active');
          setTimeout(() => {
            if (inFlight === 0) setProgressWidth(0);
          }, 220);
        }
      }, 180);
    },
  };

  // Inject Django CSRF token into every HTMX 4 fetch request.
  document.addEventListener('htmx:config:request', (event) => {
    const token = document.querySelector('meta[name="csrf-token"]')?.content;
    const headers = event.detail?.ctx?.request?.headers;
    if (token && headers) {
      headers['X-CSRFToken'] = token;
    }
  });

  // Global progress bar hooks for HTMX 4 lifecycle events + full-page navigations.
  document.addEventListener('htmx:before:request', () => progress.start());
  document.addEventListener('htmx:after:request', () => progress.done());
  document.addEventListener('htmx:error', () => progress.done());
  window.addEventListener('beforeunload', () => progress.start());

  // Initialize and auto-show Bootstrap Toasts inside a container.
  function showToasts(root) {
    if (!root || typeof bootstrap === 'undefined') return;
    const toastEls = root.querySelectorAll('.toast:not([data-sh-shown])');
    toastEls.forEach((el) => {
      el.dataset.shShown = '1';
      el.addEventListener('hidden.bs.toast', () => el.remove(), { once: true });
      bootstrap.Toast.getOrCreateInstance(el).show();
    });
  }

  const TOAST_META = {
    success: { title: 'Success', icon: 'bi-check-circle-fill' },
    danger: { title: 'Error', icon: 'bi-x-circle-fill' },
    error: { title: 'Error', icon: 'bi-x-circle-fill' },
    warning: { title: 'Warning', icon: 'bi-exclamation-triangle-fill' },
    info: { title: 'Info', icon: 'bi-info-circle-fill' },
  };

  function toast(message, level = 'info') {
    const container = document.getElementById('toast-container');
    if (!container) return;

    const meta = TOAST_META[level] || TOAST_META.info;
    const toastEl = document.createElement('div');
    toastEl.className = `toast sh-toast sh-toast-${level} border-0`;
    toastEl.setAttribute('role', 'alert');
    toastEl.setAttribute('aria-live', 'assertive');
    toastEl.setAttribute('aria-atomic', 'true');
    toastEl.setAttribute('data-bs-delay', '4500');

    const body = document.createElement('div');
    body.className = 'toast-body d-flex align-items-start gap-3 p-3';

    const iconWrap = document.createElement('span');
    iconWrap.className = 'sh-toast-icon flex-shrink-0';
    const icon = document.createElement('i');
    icon.className = `bi ${meta.icon}`;
    iconWrap.appendChild(icon);

    const textWrap = document.createElement('div');
    textWrap.className = 'flex-grow-1 min-w-0';
    const titleEl = document.createElement('div');
    titleEl.className = 'fw-bold small mb-0';
    titleEl.textContent = meta.title;
    const msgEl = document.createElement('div');
    msgEl.className = 'text-muted small';
    msgEl.textContent = String(message);
    textWrap.append(titleEl, msgEl);

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'btn-close flex-shrink-0';
    closeBtn.setAttribute('data-bs-dismiss', 'toast');
    closeBtn.setAttribute('aria-label', 'Close');

    body.append(iconWrap, textWrap, closeBtn);
    toastEl.appendChild(body);
    container.appendChild(toastEl);
    showToasts(container);
  }

  // Surface HTTP 4xx/5xx HTMX errors to the user as danger toasts.
  document.addEventListener('htmx:response:error', (event) => {
    const status = event.detail?.ctx?.response?.status ?? 'unknown';
    toast(`Something went wrong (status ${status}). Please try again.`, 'danger');
  });

  document.addEventListener('DOMContentLoaded', () => {
    const container = document.getElementById('toast-container');
    if (!container) return;

    showToasts(container);

    // Watch for out-of-band (hx-swap-oob) toasts appended by HTMX.
    const observer = new MutationObserver(() => showToasts(container));
    observer.observe(container, { childList: true });
  });

  // Reset the applicant review drawer to a Bootstrap skeleton placeholder before each HTMX load.
  document.addEventListener('click', (event) => {
    const trigger = event.target.closest('[data-sh-open-drawer]');
    if (!trigger) return;
    const body = document.getElementById('applicant-drawer-body');
    const tpl = document.getElementById('drawer-skeleton-tpl');
    if (body && tpl) {
      body.innerHTML = '';
      body.appendChild(tpl.content.cloneNode(true));
    }
  });

  window.SH = {
    progress,
    toast,
  };
})();
