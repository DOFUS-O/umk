/* УМК MVP: динамика формы вопроса, таймер и автосохранение попытки */
(function () {
  'use strict';

  function getCookie(name) {
    const m = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
    return m ? decodeURIComponent(m.pop()) : '';
  }

  /* --- Форма вопроса: показ полей по типу --- */
  const qtypeSel = document.getElementById('id_qtype');
  if (qtypeSel) {
    const blocks = document.querySelectorAll('.qblock[data-types]');
    const apply = () => {
      const t = qtypeSel.value;
      blocks.forEach(b => {
        b.classList.toggle('hidden', !b.dataset.types.split(' ').includes(t));
      });
    };
    qtypeSel.addEventListener('change', apply);
    apply();
  }

  /* --- Подтверждение удаления --- */
  document.querySelectorAll('form[data-confirm]').forEach(f => {
    f.addEventListener('submit', e => {
      if (!window.confirm(f.dataset.confirm)) e.preventDefault();
    });
  });

  /* --- Страница прохождения теста --- */
  const cfg = window.TAKE_CONFIG;
  if (!cfg) return;

  const timerEl = document.getElementById('timer');
  let left = cfg.secondsLeft;
  const submitForm = document.getElementById('submit-form');

  function doSubmit() {
    if (submitForm) submitForm.submit();
  }

  if (timerEl && left !== null) {
    const tick = () => {
      if (left <= 0) { doSubmit(); return; }
      const mm = Math.floor(left / 60), ss = left % 60;
      timerEl.textContent = mm + ':' + String(ss).padStart(2, '0');
      timerEl.classList.toggle('low', left <= 60);
      left -= 1;
    };
    tick();
    setInterval(tick, 1000);
  }

  function collectAnswer(card) {
    const t = card.dataset.qtype;
    if (t === 'single') {
      const c = card.querySelector('input[type=radio]:checked');
      return c ? parseInt(c.value, 10) : null;
    }
    if (t === 'multiple') {
      return Array.from(card.querySelectorAll('input[type=checkbox]:checked')).map(c => parseInt(c.value, 10));
    }
    if (t === 'tf') {
      const c = card.querySelector('input[type=radio]:checked');
      return c ? c.value === 'true' : null;
    }
    if (t === 'short') {
      const i = card.querySelector('input[type=text]');
      return i ? i.value : null;
    }
    if (t === 'numeric') {
      const i = card.querySelector('input');
      return i && i.value !== '' ? i.value : null;
    }
    if (t === 'matching') {
      const obj = {};
      let any = false;
      card.querySelectorAll('select[data-left]').forEach(s => {
        if (s.value) { obj[s.dataset.left] = s.value; any = true; }
      });
      return any ? obj : null;
    }
    if (t === 'ordering') {
      const rows = Array.from(card.querySelectorAll('select[data-item]'));
      const any = rows.some(s => s.value !== '');
      if (!any) return null;
      rows.sort((a, b) => (parseInt(a.value || '999', 10) - parseInt(b.value || '999', 10)));
      return rows.map(s => s.dataset.item);
    }
    if (t === 'essay') {
      const ta = card.querySelector('textarea');
      return ta ? ta.value : null;
    }
    return null;
  }

  let saveTimers = {};
  function saveCard(card) {
    const qid = parseInt(card.dataset.qid, 10);
    const hint = card.querySelector('.savehint');
    clearTimeout(saveTimers[qid]);
    saveTimers[qid] = setTimeout(() => {
      fetch(cfg.saveUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
        body: JSON.stringify({ qid: qid, answer: collectAnswer(card) })
      }).then(r => r.json()).then(data => {
        if (data.finished) { window.location.href = cfg.resultUrl; return; }
        if (hint) { hint.textContent = '✓ ответ сохранён'; setTimeout(() => hint.textContent = '', 2500); }
      }).catch(() => { if (hint) hint.textContent = '⚠ ошибка сохранения, повторите ввод'; });
    }, 400);
  }

  document.querySelectorAll('.qcard[data-qid]').forEach(card => {
    card.addEventListener('change', () => saveCard(card));
    card.addEventListener('input', e => {
      if (e.target.matches('input[type=text], textarea, input[type=number]')) saveCard(card);
    });
  });
})();
