
const KEY = 'shtab_ai_tasks_v1';
const APIKEY = 'shtab_ai_api_base_v2';
const TOKENKEY = 'shtab_ai_access_token_v1';
const PROJECTKEY = 'shtab_ai_current_project_v1';
const models = ['ChatGPT', 'Claude', 'Gemini'];
let tasks = JSON.parse(localStorage.getItem(KEY) || '[]');
let projects = [];
let serverTasks = [];
let current = null;
let currentProject = Number(localStorage.getItem(PROJECTKEY)) || null;

const $ = id => document.getElementById(id);

function saveLocal() {
  localStorage.setItem(KEY, JSON.stringify(tasks));
}

function esc(value = '') {
  return String(value).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;',
    '"': '&quot;', "'": '&#39;'
  }[c]));
}

function toast(message) {
  $('toast').textContent = message;
  $('toast').classList.add('show');
  setTimeout(() => $('toast').classList.remove('show'), 2600);
}

function apiBase() {
  return (localStorage.getItem(APIKEY) || '').replace(/\/$/, '');
}

async function api(path, body) {
  const base = apiBase();
  if (!base) throw Error('Сначала укажи адрес API-сервера в настройках.');

  const response = await fetch(base + path, {
    method: body ? 'POST' : 'GET',
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined
  });

  const data = await response.json().catch(() => ({
    detail: 'Сервер вернул некорректный ответ'
  }));

  if (!response.ok) {
    throw Error(
      typeof data.detail === 'string'
        ? data.detail
        : `Ошибка API ${response.status}`
    );
  }

  return data;
}

function nav(id) {
  document.querySelectorAll('.screen').forEach(x =>
    x.classList.remove('active')
  );

  $(id).classList.add('active');

  if (id === 'home') home();
  if (id === 'tasks') loadTasksScreen();
  if (id === 'settings') loadApiSettings();
}

document.querySelectorAll('[data-nav]').forEach(button => {
  button.onclick = () => nav(button.dataset.nav);
});

$('newTask').onclick = () => nav('create');

function addProjectInterface() {
  const createScreen = $('create');
  const tasksScreen = $('tasks');

  if (!$('projectSelect')) {
    const block = document.createElement('div');
    block.className = 'panel';
    block.innerHTML = `
      <b>Проект</b>
      <p class="muted">Выбери проект, к которому будет привязана задача.</p>
      <select id="projectSelect">
        <option value="">Без проекта</option>
      </select>
      <button class="secondary" id="createProjectFromTask">
        ＋ Создать проект
      </button>
    `;

    const modeLabel = createScreen.querySelector('label');
    createScreen.insertBefore(block, modeLabel);
  }

  if (!$('projectManagement')) {
    const block = document.createElement('div');
    block.id = 'projectManagement';
    block.className = 'panel';
    block.innerHTML = `
      <b>Мои проекты</b>
      <div id="projectList" class="muted">Загрузка проектов…</div>
      <button class="secondary" id="createProject">
        ＋ Новый проект
      </button>
      <button class="secondary" id="showLocalTasks">
        Локальные задачи для переноса
      </button>
      <div id="localMigration"></div>
    `;

    tasksScreen.insertBefore(block, $('all'));
  }

  $('createProjectFromTask').onclick = createProject;
  $('createProject').onclick = createProject;
  $('showLocalTasks').onclick = showLocalTasks;
}

async function loadProjects() {
  projects = await api('/api/projects');
  renderProjects();
}

function renderProjects() {
  const select = $('projectSelect');

  if (select) {
    const selected = select.value;

    select.innerHTML =
      '<option value="">Без проекта</option>' +
      projects.map(project => `
        <option value="${project.id}">
          ${esc(project.name)}
        </option>
      `).join('');

    if (selected) select.value = selected;
  }

  const list = $('projectList');

  if (list) {
    list.innerHTML = projects.length
      ? projects.map(project => `
          <div class="task-card">
            <b>${esc(project.name)}</b>
            <p class="muted">${esc(project.description || '')}</p>
            <button class="secondary"
              data-project="${project.id}">
              Открыть задачи проекта
            </button>
          </div>
        `).join('')
      : '<p>Проектов пока нет.</p>';

    list.onclick = event => {
  const button = event.target.closest('[data-project]');
  if (!button) return;

  event.preventDefault();
  event.preventDefault();
currentProject = Number(button.dataset.project);
localStorage.setItem(PROJECTKEY, String(currentProject));
loadTasksScreen();
  }
}

async function createProject() {
  const name = prompt('Название нового проекта:');
  if (!name || !name.trim()) return;

  const description = prompt('Описание проекта (необязательно):') || '';

  try {
    const project = await api('/api/projects', {
      name: name.trim(),
      description: description.trim()
    });

    await loadProjects();

    if ($('projectSelect')) {
      $('projectSelect').value = String(project.id);
    }

    toast('Проект создан');
  } catch (error) {
    toast(error.message);
  }
}

async function loadTasks() {
  const query = currentProject
    ? `?project_id=${currentProject}`
    : '';

  serverTasks = await api('/api/tasks' + query);
}

function taskCard(task, local = false) {
  const date = task.created_at || task.created;

  return `
    <article class="task-card" data-task-id="${esc(task.id)}"
      data-local="${local}">
      <b>${esc(task.title)}</b>
      <small>${date ? new Date(date).toLocaleString('ru-RU') : ''}</small>
      <br>
      <span class="tag">
        ${local ? 'Локальная задача' : 'Серверная задача'}
      </span>
    </article>
  `;
}

function bindTaskCards() {
  document.querySelectorAll('[data-task-id]').forEach(card => {
    card.onclick = () => {
      const id = card.dataset.taskId;
      const isLocal = card.dataset.local === 'true';

      if (isLocal) {
        openLocal(id);
      } else {
        openServer(Number(id));
      }
    };
  });
}

async function home() {
  try {
    await loadTasks();
    $('activeCount').textContent =
      serverTasks.filter(t => t.status !== 'done').length;

    $('doneCount').textContent =
      serverTasks.filter(t => t.status === 'done').length;

    $('recent').innerHTML = serverTasks.slice(0, 4)
      .map(t => taskCard(t))
      .join('') || '<div class="task-card">Пока нет задач.</div>';

    bindTaskCards();
  } catch (error) {
    $('recent').innerHTML = `
      <div class="task-card">
        Не удалось загрузить задачи: ${esc(error.message)}
      </div>
    `;

    $('activeCount').textContent = '—';
    $('doneCount').textContent = '—';
  }
}

async function loadTasksScreen() {
  addProjectInterface();

  try {
    await loadProjects();
    await loadTasks();

    $('all').innerHTML = `
      ${currentProject ? `
        <button class="back" id="allProjects">
          ← Все проекты
        </button>
      ` : ''}
      ${serverTasks.map(t => taskCard(t)).join('')}
      ${tasks.map(t => taskCard(t, true)).join('')}
    `;

    if ($('allProjects')) {
          if ($('allProjects')) {
      $('allProjects').onclick = () => {
        currentProject = null;
        localStorage.removeItem(PROJECTKEY);
        loadTasksScreen();
      };
    }

    bindTaskCards();    bindTaskCards();
  } catch (error) {
    $('all').innerHTML = `
      <div class="task-card">
        Ошибка загрузки: ${esc(error.message)}
      </div>
    `;
  }
}

function homeFallback() {
  $('activeCount').textContent =
    tasks.filter(t => t.status !== 'done').length;

  $('doneCount').textContent =
    tasks.filter(t => t.status === 'done').length;

  $('recent').innerHTML = tasks.slice(0, 4)
    .map(t => taskCard(t, true))
    .join('') || '<div class="task-card">Пока нет задач.</div>';

  bindTaskCards();
}

$('createTask').onclick = async () => {
  const title = $('title').value.trim();
  const brief = $('brief').value.trim();

  if (!title || !brief) {
    return toast('Добавь название и описание');
  }

  try {
    const projectValue = $('projectSelect')?.value || '';

    const data = await api('/api/tasks', {
      title,
      brief,
      mode: $('mode').value,
      project_id: projectValue ? Number(projectValue) : null
    });

    currentProject = data.project_id || null;

    $('title').value = '';
    $('brief').value = '';

    toast('Задача сохранена в PostgreSQL');
    await openServer(data.id);
  } catch (error) {
    toast('Не удалось создать задачу: ' + error.message);
  }
};

function openLocal(id) {
  const task = tasks.find(t => t.id === id);
  if (!task) return;

  if (task.serverId) {
    openServer(Number(task.serverId), task);
    return;
  }

  current = task;
  current._local = true;
  nav('task');
  detail();
}

async function openServer(id, localCopy = null) {
  try {
    const list = await api('/api/tasks');
    const task = list.find(t => t.id === id);

    if (!task) throw Error('Задача не найдена');

    current = {
  ...task,
  answers: { ChatGPT: '', Claude: '', Gemini: '' },
  critiques: { ChatGPT: '', Claude: '', Gemini: '' },
  revisions: { ChatGPT: '', Claude: '', Gemini: '' },
  arbitration: '',
  final: '',
  approved: {
    critique: false,
    revision: false,
    arbitration: false,
    final: false
  },
  ...(localCopy || {}),
  id,
  serverId: id,
  _local: false
    };
    await loadHistory();
    nav('task');
    detail();
  } catch (error) {
    toast(error.message);
  }
}

async function loadHistory() {
  if (!current || current._local) return;

  const history = await api(
    `/api/tasks/${current.serverId || current.id}/history`
  );

  current.history = history.runs || [];

  const latest = current.history[current.history.length - 1];

  if (!latest) return;

  current.answers = {
  ...(latest.answers || {}),
  ...Object.fromEntries(
    Object.entries(current.answers || {}).filter(([, value]) => value)
  )
};

current.critiques = {
  ...(latest.critiques || {}),
  ...Object.fromEntries(
    Object.entries(current.critiques || {}).filter(([, value]) => value)
  )
};

current.revisions = {
  ...(latest.revisions || {}),
  ...Object.fromEntries(
    Object.entries(current.revisions || {}).filter(([, value]) => value)
  )
};

  latest.results?.forEach(result => {
    if (result.status !== 'completed') return;

    if (latest.stage === 'independent') {
      current.answers[result.provider] ||= result.response_text;
    }

    if (latest.stage === 'peer_review') {
      current.critiques[result.provider] ||= result.response_text;
    }

    if (latest.stage === 'revision') {
      current.revisions[result.provider] ||= result.response_text;
    }

    if (latest.stage === 'arbitration') {
      current.arbitration +=
        `\n\n[${result.provider}]\n${result.response_text}`;
    }
  });
}

function runButton(stage, label, disabled = false) {
  return `
    <button class="secondary" id="run_${stage}"
      ${disabled ? 'disabled' : ''}>
      ${label}
    </button>
    <p class="muted" id="status_${stage}"></p>
  `;
}

function detail() {
  const t = current;
  if (!t) return;

  t.answers ||= {};
  t.critiques ||= {};
  t.revisions ||= {};
  t.approved ||= {};

  models.forEach(model => {
    t.answers[model] ||= '';
    t.critiques[model] ||= '';
    t.revisions[model] ||= '';
  });

  const html = `
    <p class="eyebrow">РАБОЧАЯ ЗАДАЧА</p>
    <h1>${esc(t.title)}</h1>
    <p class="muted">${esc(t.brief)}</p>

    ${!t._local ? `
      <p class="tag">Сохранена на сервере · ID ${t.id}</p>
      <button class="secondary" id="refreshHistory">
        Обновить историю
      </button>
      <div id="historyInfo" class="muted">
        Запусков в истории: ${(t.history || []).length}
      </div>
    ` : `
      <p class="tag">Локальная задача</p>
      <button class="secondary" id="migrateCurrent">
        Перенести в проект
      </button>
    `}

    <div class="stage">
      <h3>1. Независимые ответы</h3>
      <p>Каждый участник выполняет задачу независимо.</p>
      ${runButton('independent', 'Запустить независимый раунд')}
      ${models.map(m => `
        <label>${m}
          <textarea data-a="${m}"
            placeholder="Вставь ответ ${m}...">${esc(t.answers[m])}</textarea>
        </label>
      `).join('')}
      <button class="primary" id="saveA">Сохранить ответы</button>
    </div>

    <div class="stage">
      <h3>2. Перекрёстная критика</h3>
      ${runButton('peer_review', 'Запустить раунд критики',
        !Object.values(t.answers).some(x => x.trim()))}
      ${models.map(m => `
        <label>${m} — критические замечания
          <textarea data-c="${m}">${esc(t.critiques[m])}</textarea>
        </label>
      `).join('')}
      <button class="secondary" id="approveC">
        Сохранить критику
      </button>
    </div>

    <div class="stage">
      <h3>3. Ответ на критику</h3>
      ${runButton('revision', 'Запустить повторную проверку',
        !Object.values(t.critiques).some(x => x.trim()))}
      ${models.map(m => `
        <label>${m} — ответ на критику
          <textarea data-r="${m}">${esc(t.revisions[m])}</textarea>
        </label>
      `).join('')}
      <button class="secondary" id="approveR">
        Сохранить повторную проверку
      </button>
    </div>

    <div class="stage">
      <h3>4. Арбитраж</h3>
      ${runButton('arbitration', 'Запустить арбитраж',
        !Object.values(t.revisions).some(x => x.trim()))}
      <label>Результат арбитража
        <textarea id="arbitration">${esc(t.arbitration || '')}</textarea>
      </label>
      <button class="secondary" id="approveArb">
        Подтвердить арбитраж
      </button>
    </div>

    <div class="stage">
      <h3>5. Итоговое решение</h3>
      <textarea id="final"
        placeholder="Итоговый вывод координатора...">${esc(t.final || '')}</textarea>
      <button class="primary" id="approveF"
        ${t.approved.arbitration ? '' : 'disabled'}>
        Утвердить итог
      </button>
    </div>

    <button class="secondary" id="txt">
      Скачать отчёт TXT
    </button>
  `;

  $('detail').innerHTML = html;

  $('saveA').onclick = () => {
    models.forEach(m =>
      t.answers[m] = document.querySelector(`[data-a="${m}"]`).value.trim()
    );

    if (!Object.values(t.answers).some(x => x.trim())) {
      return toast('Добавь хотя бы один ответ');
    }

    persistLocal();
    detail();
    toast('Ответы сохранены');
  };

  $('approveC').onclick = () => {
    models.forEach(m =>
      t.critiques[m] = document.querySelector(`[data-c="${m}"]`).value.trim()
    );

    t.approved.critique = true;
    persistLocal();
    detail();
    toast('Критика сохранена');
  };

  $('approveR').onclick = () => {
    models.forEach(m =>
      t.revisions[m] = document.querySelector(`[data-r="${m}"]`).value.trim()
    );

    t.approved.revision = true;
    persistLocal();
    detail();
    toast('Повторная проверка сохранена');
  };

  $('approveArb').onclick = () => {
    t.arbitration = $('arbitration').value.trim();

    if (!t.arbitration) return toast('Добавь результат арбитража');

    t.approved.arbitration = true;
    persistLocal();
    detail();
    toast('Арбитраж подтверждён');
  };

  $('final').oninput = () => {
    t.final = $('final').value;
    persistLocal();
  };

  $('approveF').onclick = () => {
    if (!t.final.trim()) return toast('Добавь итоговый вывод');

    t.approved.final = true;
    t.status = 'done';
    persistLocal();
    detail();
    toast('Итог утверждён');
  };

  $('txt').onclick = () =>
    download('shtab-report.txt', report(t), 'text/plain');

  ['independent', 'peer_review', 'revision', 'arbitration']
    .forEach(stage => {
      const button = $(`run_${stage}`);
      if (button) button.onclick = () => runStage(stage, button);
    });

  if ($('refreshHistory')) {
    $('refreshHistory').onclick = async () => {
      try {
        await loadHistory();
        detail();
        toast('История обновлена');
      } catch (error) {
        toast(error.message);
      }
    };
  }

  if ($('migrateCurrent')) {
    $('migrateCurrent').onclick = () => migrateTask(t);
  }
}

function persistLocal() {
  if (!current) return;
if (current._local && !current.serverId) {
  saveLocal();
  return;
}
  const serverId = current.serverId || current.id;

  let localTask = tasks.find(
    task => Number(task.serverId) === Number(serverId)
  );

  if (!localTask) {
    localTask = {
      ...current,
      id: `server-${serverId}`,
      serverId,
      _local: false
    };

    tasks.push(localTask);
  } else {
    Object.assign(localTask, current, {
      id: localTask.id,
      serverId,
      _local: false
    });
  }

  saveLocal();
}

async function runStage(stage, button) {
  const t = current;
  button.disabled = true;

  const status = $(`status_${stage}`);
  status.textContent = 'Штаб отправляет задания…';

  try {
    const data = await api('/api/run', {
      title: t.title,
      brief: t.brief,
      mode: t.mode || 'expert',
      stage,
      task_id: t.serverId || (t._local ? null : t.id),
      answers: t.answers,
      critiques: t.critiques,
      revisions: t.revisions,
      provider_selection: models
    });

    if (t._local && data.task_id) {
  t.serverId = data.task_id;
  t._local = false;
  saveLocal();

  toast('Задача привязана к PostgreSQL');
}

    for (const result of data.results) {
      if (result.status === 'completed') {
        if (stage === 'independent') {
          t.answers[result.provider] = result.text;
        }

        if (stage === 'peer_review') {
          t.critiques[result.provider] = result.text;
        }

        if (stage === 'revision') {
          t.revisions[result.provider] = result.text;
        }

        if (stage === 'arbitration') {
          t.arbitration +=
            `\n\n[${result.provider}]\n${result.text}`;
        }
      }
    }

    persistLocal();

    await loadHistory();
    detail();

    const manual = data.results.filter(r => r.status !== 'completed');

    if (manual.length) {
      const prompts = manual.map(r =>
        `--- ${r.provider} ---\n${r.prompt}`
      ).join('\n\n');

      const box = document.createElement('div');
      box.className = 'stage';
      box.innerHTML = `
        <h3>Ручные задания (${manual.length})</h3>
        <textarea id="manualPrompts" rows="12"></textarea>
        <button class="secondary" id="copyPrompts">
          Скопировать задания
        </button>
      `;

      $('detail').appendChild(box);
      $('manualPrompts').value = prompts;

      $('copyPrompts').onclick = async () => {
        try {
          await navigator.clipboard.writeText(prompts);
          toast('Задания скопированы');
        } catch {
          toast('Выдели текст и скопируй вручную');
        }
      };
    }

    toast(`Готово: API ${data.completed_count}, вручную ${data.manual_count}`);
  } catch (error) {
    status.textContent = error.message;
    toast(error.message);
  } finally {
    const buttonAgain = $(`run_${stage}`);
    if (buttonAgain) buttonAgain.disabled = false;
  }
}

async function showLocalTasks() {
  const box = $('localMigration');

  if (!tasks.length) {
    box.innerHTML = '<p>Локальных задач нет.</p>';
    return;
  }

  try {
    await loadProjects();

    box.innerHTML = `
      <p>Выбери проект для переноса старых задач.</p>
      <select id="migrationProject">
        <option value="">Без проекта</option>
        ${projects.map(p => `
          <option value="${p.id}">${esc(p.name)}</option>
        `).join('')}
      </select>
      ${tasks.map(t => `
        <div class="task-card">
          <b>${esc(t.title)}</b>
          <button class="secondary" data-migrate="${esc(t.id)}">
            Перенести
          </button>
        </div>
      `).join('')}
    `;

    box.querySelectorAll('[data-migrate]').forEach(button => {
      button.onclick = async () => {
        const task = tasks.find(t => t.id === button.dataset.migrate);
        await migrateTask(task, $('migrationProject').value);
      };
    });
  } catch (error) {
    box.textContent = error.message;
  }
}

async function migrateTask(task, projectId = '') {
  if (task.serverId) {
    toast('Задача уже перенесена в PostgreSQL');
    return;
  }

  if (!projectId && $('migrationProject')) {
    projectId = $('migrationProject').value;
  }

  try {
    const created = await api('/api/tasks', {
      title: task.title,
      brief: task.brief,
      mode: task.mode || 'expert',
      project_id: projectId ? Number(projectId) : null
    });
task.serverId = created.id;
saveLocal();
    toast(`Задача перенесена. Новый ID: ${created.id}`);

    await loadTasksScreen();
  } catch (error) {
    toast('Ошибка переноса: ' + error.message);
  }
}

function report(t) {
  return `
ШТАБ ИИ — ОТЧЁТ

${t.title}

ЗАДАЧА
${t.brief}

${models.map(m => `
ОТВЕТ ${m}
${t.answers[m]}

КРИТИКА ${m}
${t.critiques[m]}

ПОВТОРНАЯ ПРОВЕРКА ${m}
${t.revisions[m]}
`).join('\n')}

АРБИТРАЖ
${t.arbitration || ''}

ИТОГ
${t.final || ''}
`;
}

function download(name, data, type) {
  const a = document.createElement('a');
  const url = URL.createObjectURL(new Blob([data], { type }));

  a.href = url;
  a.download = name;
  a.click();

  URL.revokeObjectURL(url);
}

$('export').onclick = () =>
  download('shtab-archive.json', JSON.stringify(tasks, null, 2),
    'application/json');

$('import').onchange = async event => {
  try {
    const file = event.target.files[0];
    if (!file) return;

    const data = JSON.parse(await file.text());
    if (!Array.isArray(data)) throw Error();

    tasks = data;
    saveLocal();
    homeFallback();
    toast('Архив импортирован');
  } catch {
    toast('Ошибка импорта');
  }
};

function loadApiSettings() {
  $('apiBase').value = apiBase();
  $('apiToken').value = localStorage.getItem(TOKENKEY) || '';
  checkProviders();
}

async function checkProviders() {
  const output = $('providerStatus');

  if (!apiBase()) {
    output.textContent = 'Адрес API не задан.';
    return;
  }

  output.textContent = 'Проверка подключения…';

  try {
    const data = await api('/health');

    output.innerHTML = `
      <p>Backend ${esc(data.version)} — доступен</p>
      <p>PostgreSQL: ${esc(data.database || 'неизвестно')}</p>
      ${Object.entries(data.providers).map(([name, value]) => `
        <p>${esc(name)}: ${
          value.configured ? 'API подключён' : 'ручной режим'
        } · ${esc(value.model)}</p>
      `).join('')}
    `;
  } catch (error) {
    output.textContent = 'Не удалось подключиться: ' + error.message;
  }
}

$('saveApi').onclick = () => {
  localStorage.setItem(
    APIKEY,
    $('apiBase').value.trim().replace(/\/$/, '')
  );

  // Токен пока сохраняется для совместимости со старой настройкой.
  // Beta 0.4 его не проверяет и не требует.
  localStorage.setItem(TOKENKEY, $('apiToken').value.trim());

  checkProviders();
  toast('Настройки сохранены');
};

addProjectInterface();

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('./sw.js').catch(() => {});
}

homeFallback();

if (apiBase()) {
  home();
}
