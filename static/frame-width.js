(() => {
  if (window.self !== window.top) return;
  const root = document.documentElement;
  const container = document.querySelector('[data-resizable-frame]');
  if (!container) return;
  const standardWidth = Number(container.dataset.resizableFrame);
  const storageKey = container.dataset.frameWidthKey;
  const grip = document.createElement('button');
  grip.type = 'button';
  grip.className = 'frame-width-grip';
  grip.textContent = '⋮';
  grip.title = 'ドラッグまたは左右キーで幅を変更。ダブルクリックで既定の幅に戻す';
  grip.setAttribute('aria-label', grip.title);
  document.body.append(grip);
  let desiredWidth = standardWidth;
  try { desiredWidth = parseInt(localStorage.getItem(storageKey), 10) || standardWidth; } catch {}

  function apply(width, save = false) {
    const max = Math.max(300, document.documentElement.clientWidth - 24);
    const min = Math.min(900, max);
    const current = Math.round(Math.min(max, Math.max(min, width)));
    root.style.setProperty('--wrap-max', current + 'px');
    grip.style.left = Math.min(container.getBoundingClientRect().right - 10, max) + 'px';
    if (save) {
      desiredWidth = current;
      try { localStorage.setItem(storageKey, String(current)); } catch {}
    }
  }

  let start = null;
  grip.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    start = { id: event.pointerId, x: event.clientX, width: container.getBoundingClientRect().width };
    grip.setPointerCapture(event.pointerId);
  });
  grip.addEventListener('pointermove', event => {
    if (start?.id === event.pointerId) apply(start.width + 2 * (event.clientX - start.x), true);
  });
  grip.addEventListener('lostpointercapture', () => { start = null; });
  grip.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home'].includes(event.key)) return;
    event.preventDefault();
    apply(event.key === 'Home' ? standardWidth :
      container.getBoundingClientRect().width + (event.key === 'ArrowLeft' ? -40 : 40), true);
  });
  grip.addEventListener('dblclick', () => {
    desiredWidth = standardWidth;
    try { localStorage.removeItem(storageKey); } catch {}
    apply(desiredWidth);
  });
  window.addEventListener('resize', () => apply(desiredWidth));
  apply(desiredWidth);
})();
