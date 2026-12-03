'use strict';

// Page logic for the bulletin board GUI. Requests are the same JSON objects client.py sends,
// passed to gui_client.py, which writes them to the server's TCP socket.

const PUBLIC = 0; // Board key for the public board; groups use their server IDs (1-5)
const GROUP_COLORS = { 1: '#5B6475', 2: '#D2691E', 3: '#B23A7A', 4: '#B8901A', 5: '#2E8B6F' }; // Wayfinding only
const PUBLIC_COLOR = '#2346D8';
const AVATAR_COLORS = [ // Background and text pairs, picked from the username so each person keeps one colour
  ['#DCE3FF', '#1A33A3'], ['#FDE3D2', '#9A4510'], ['#D6F0E4', '#17684A'],
  ['#ECE3F7', '#5B3A8A'], ['#FBE4EE', '#8E2A5E'], ['#F4EBCB', '#6E520A']
];
const ICONS = { // Inline SVG paths, all drawn on a 24px grid with round caps
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3z"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  send: '<path d="M4 12l16-8-6 16-2.5-6.5L4 12z"/>',
  pencil: '<path d="M5 19h4L19 9l-4-4L5 15v4z"/>',
  minus: '<path d="M6 12h12"/>',
  ok: '<circle cx="12" cy="12" r="9"/><path class="draw" pathLength="1" d="M8 12.5l2.5 2.5L16 9.5"/>',
  alert: '<circle cx="12" cy="12" r="9"/><path class="draw" pathLength="1" d="M12 8v5M12 16h.01"/>',
  power: '<path d="M12 3v8M6.3 6.8a8 8 0 1 0 11.4 0"/>',
  logout: '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'
};
const LOGO = '<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="1" y="1" width="24" height="24" rx="7" fill="#16181D"/><rect x="6" y="7" width="9" height="2.4" rx="1.2" fill="#F2F3EF"/><rect x="6" y="11.8" width="14" height="2.4" rx="1.2" fill="#F2F3EF"/><rect x="6" y="16.6" width="11" height="2.4" rx="1.2" fill="#2346D8"/></svg>';

const $ = (id) => document.getElementById(id);

// Everything the page shows comes from this state
const state = {
  phase: 'connect',      // connect: no server connection, join: connected but not on the board, app: on the board
  host: '127.0.0.1',
  port: '5000',
  username: '',
  groups: [],            // [{id, name}] as sent by the server
  boards: {},            // Board key -> posts, members, activity, unread count, selection
  board: PUBLIC,         // Board currently on screen
  status: null,          // Last server confirmation or error, {text, kind}
  connectError: '',
  connectNote: '',
  openError: '',
  offline: '',           // Reason the connection was lost, empty while connected
  composing: false,
  busy: false,
  streamReady: false,    // True once the event stream from gui_client.py is open
  elsewhere: false,      // True when the app is open in another tab, so this page waits for Use it here
  joining: false,        // True while a join request waits for its reply
  posting: false,        // True while a post waits for its reply, so a double click can't post twice
  pending: [],           // Requests waiting for their reply, oldest first. The server answers in order.
  followups: { users: 0, groups: 0 } // Lists the server sends after a join without being asked
};

// One board's view of the world
function newBoard(member) {
  return { member, posts: new Map(), members: new Set(), activity: [], unread: 0, selected: null, loading: null };
}

function board(key) {
  if (!state.boards[key]) state.boards[key] = newBoard(key === PUBLIC);
  return state.boards[key];
}

function boardName(key) {
  if (key === PUBLIC) return 'Public board';
  const group = state.groups.find((g) => g.id === key);
  return group ? group.name : 'Group ' + key;
}

function boardColor(key) {
  return key === PUBLIC ? PUBLIC_COLOR : (GROUP_COLORS[key] || '#5B6475');
}

// ---------- small helpers ----------

function esc(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function icon(name, size = 16, stroke = 1.9) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${stroke}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;
}

function avatar(name, size = '', withPresence = false) {
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
  const [bg, fg] = AVATAR_COLORS[hash % AVATAR_COLORS.length];
  const initial = esc((name.trim()[0] || '?').toUpperCase());
  const dot = withPresence ? '<span class="presence"></span>' : '';
  return `<span class="avatar ${size}" style="background:${bg};color:${fg}" aria-hidden="true">${initial}${dot}</span>`;
}

// Post dates are UTC ISO-8601 from the server, e.g. 2026-12-02T18:11:40Z
function shortTime(iso) {
  return iso ? iso.slice(11, 16) : '';
}

function prettyDate(iso) {
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const [y, m, d] = iso.slice(0, 10).split('-');
  return `${months[parseInt(m, 10) - 1]} ${parseInt(d, 10)}, ${y} at ${iso.slice(11, 16)} UTC`;
}

function nowTime() {
  return new Date().toISOString().slice(11, 16);
}

function placeName(key) {
  return key === PUBLIC ? 'the board' : boardName(key);
}

function addActivity(key, kind, text) {
  const b = board(key);
  b.activity.unshift({ kind, text, time: nowTime() });
  b.activity.length = Math.min(b.activity.length, 8);
}

// Keeps a body fetched earlier when only a summary arrives later
function addPost(key, post) {
  const b = board(key);
  const old = b.posts.get(post.id) || {};
  b.posts.set(post.id, { ...old, id: post.id, sender: post.sender, post_date: post.post_date, subject: post.subject, body: post.body ?? old.body, unseen: old.unseen });
  return b.posts.get(post.id);
}

// Shortens long subjects in one-line places like the activity feed
function clip(text, max = 80) {
  return text.length > max ? text.slice(0, max - 1) + '…' : text;
}

function say(text, kind) {
  state.status = { text, kind, at: Date.now() };
}

// ---------- talking to gui_client.py ----------

async function postJson(path, data) {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
  return response.json();
}

let sendChain = Promise.resolve(); // Sends one request at a time so replies come back in the same order

// Sends one protocol request and remembers what it was for, so its reply can be matched
function send(request, meta = {}) {
  const entry = { type: request.type, ...meta };
  state.pending.push(entry);
  sendChain = sendChain
    .then(() => postJson('/send', request))
    .then((reply) => {
      if (!reply.ok) {
        state.pending = state.pending.filter((e) => e !== entry);
        say(reply.message, 'err');
        render();
      }
    })
    .catch(() => {
      state.pending = state.pending.filter((e) => e !== entry);
      lostConnection('The GUI helper (gui_client.py) stopped. Start it again, then reconnect.');
    });
}

// Takes the oldest waiting request if it is one of the given types
function takePending(...types) {
  if (state.pending.length && types.includes(state.pending[0].type)) return state.pending.shift();
  return {};
}

function lostConnection(reason) {
  state.pending = [];
  state.joining = false;
  state.posting = false;
  if (state.phase === 'app') {
    state.offline = reason;
    state.composing = false;
  } else {
    state.phase = 'connect';
    state.connectError = reason;
  }
  render();
}

// ---------- server messages ----------

function handleMessage(m) {
  const key = typeof m.group === 'number' ? m.group : PUBLIC;

  switch (m.type) {
    case 'bridge_disconnected': // Sent by gui_client.py when the server closes the connection
      lostConnection(`Lost the connection to ${state.host}:${state.port}.`);
      return;

    case 'bridge_busy':       // Sent by gui_client.py when another tab already has the app open
    case 'bridge_taken_over': // Sent by gui_client.py when Use it here was selected in another tab
      events.close();
      state.elsewhere = true;
      state.streamReady = false;
      state.phase = 'connect';
      state.pending = [];
      state.offline = '';
      state.joining = false;
      state.connectError = m.type === 'bridge_busy'
        ? 'Bulletin is already open in another tab or window. Use that tab, or select Use it here to move it to this tab.'
        : 'Bulletin was moved to another tab or window. Select Use it here to move it back to this tab.';
      return;

    case 'ok':
    case 'error':
      if (!state.pending.length) return; // Not a reply to anything this page sent
      if (m.type === 'ok') handleOk(m, takePending(...Object.keys(OK_REQUESTS)));
      else handleError(m, state.pending.shift());
      return;

    case 'users': {
      if (!m.hasOwnProperty('group') && state.followups.users > 0) state.followups.users--;
      else if (m.hasOwnProperty('group') && state.followups.groupUsers > 0) state.followups.groupUsers--;
      else takePending('users', 'groupusers');
      const b = board(key);
      b.members = new Set(m.users);
      b.members.add(state.username); // Lists sent after a join leave out the user who joined
      return;
    }

    case 'groups':
      if (state.followups.groups > 0) state.followups.groups--;
      else takePending('groups');
      state.groups = m.groups;
      return;

    case 'history':
      for (const post of m.messages) addPost(key, post);
      return;

    case 'message': {
      const request = takePending('message', 'groupmessage');
      const b = board(key);
      addPost(key, m);
      b.loading = null;
      if (request.purpose) b.selected = m.id;
      if (request.purpose === 'open') { state.openError = ''; $('open-id').value = ''; }
      return;
    }

    case 'new_post': { // Someone else posted; only the summary arrives
      const b = board(key);
      const post = addPost(key, m);
      post.unseen = true;
      addActivity(key, 'post', `${m.sender} posted “${clip(m.subject)}”`);
      if (key !== state.board) b.unread++;
      return;
    }

    case 'user_joined':
      board(key).members.add(m.username);
      addActivity(key, 'join', `${m.username} joined ${placeName(key)}`);
      return;

    case 'user_left':
      board(key).members.delete(m.username);
      addActivity(key, 'leave', `${m.username} left ${placeName(key)}`);
      return;
  }
}

// Request types whose success reply is an ok message
const OK_REQUESTS = { join: 1, leave: 1, post: 1, grouppost: 1, groupjoin: 1, groupleave: 1 };

function handleOk(m, request) {
  switch (m.action) {
    case 'join':
      clearTimeout(joinTimer);
      state.joining = false;
      state.username = request.username || state.username;
      state.phase = 'app';
      state.boards = {};
      state.board = PUBLIC;
      state.offline = '';
      state.connectError = '';
      state.connectNote = '';
      state.followups = { users: 1, groups: 1, groupUsers: 0 }; // users, history, and groups follow this reply
      say(m.message, 'ok');
      addActivity(PUBLIC, 'join', 'You joined the board');
      return;

    case 'leave': // Still connected, so the join screen asks for a name again
      state.phase = 'join';
      state.composing = false;
      state.connectError = '';
      state.connectNote = 'You left the public board and your groups. Pick a name to join again.';
      return;

    case 'post':
    case 'grouppost':
      state.posting = false;
      clearComposer();
      say(m.message, 'ok');
      // Fetch the stored post so the reader shows the server's own date and body
      if (m.action === 'post') send({ type: 'message', id: m.id }, { purpose: 'own' });
      else send({ type: 'groupmessage', group: m.group, id: m.id }, { purpose: 'own' });
      addActivity(m.action === 'post' ? PUBLIC : m.group, 'post', `You posted message ${m.id}`);
      return;

    case 'groupjoin':
      state.boards[m.group] = newBoard(true);
      state.followups.groupUsers = (state.followups.groupUsers || 0) + 1; // users and history follow this reply
      state.board = m.group;
      state.composing = false;
      state.openError = '';
      say(m.message, 'ok');
      addActivity(m.group, 'join', `You joined ${boardName(m.group)}`);
      return;

    case 'groupleave':
      state.boards[m.group] = newBoard(false); // Group posts and members are private again
      if (state.board === m.group) state.composing = false;
      say(m.message, 'ok');
      return;
  }
}

function handleError(m, request) {
  if (request.type === 'post' || request.type === 'grouppost') state.posting = false;
  if (request.type === 'join') {
    clearTimeout(joinTimer);
    state.joining = false;
    state.connectError = m.message;
    state.busy = false;
  } else if (request.purpose === 'open') {
    state.openError = m.message;
  } else {
    if (request.purpose === 'sel' && state.boards[request.board]) state.boards[request.board].loading = null;
    // An old copy of server.py (started before a feature existed) answers newer requests this way
    const hint = m.message === 'Unknown request type.'
      ? ` The server at ${state.host}:${state.port} is running an older server.py. Stop it and start it again from the current code.` : '';
    say(m.message + hint, 'err');
  }
}

// ---------- user actions ----------

async function onConnectSubmit(event) {
  event.preventDefault();
  if (state.elsewhere) { useHere(); return; }
  if (state.busy || state.joining) return;
  state.connectError = '';
  const username = $('username').value.trim();

  if (state.phase === 'connect') {
    state.host = $('host').value.trim() || '127.0.0.1';
    state.port = $('port').value.trim() || '5000';
    state.busy = true;
    render();

    let reply;
    try {
      reply = await postJson('/connect', { host: state.host, port: state.port });
    } catch (error) {
      reply = { ok: false, message: 'The GUI helper (gui_client.py) is not running. Start it with python3 gui_client.py.' };
    }
    state.busy = false;

    if (!reply.ok) {
      // Turn system errors like "[Errno 61] Connection refused" into a plain next step
      state.connectError = reply.message.startsWith('Could not connect')
        ? `Could not connect to ${state.host}:${state.port}. Check that server.py is running there and the port is right.`
        : reply.message;
      render();
      return;
    }
    state.phase = 'join';
    state.offline = '';
  }

  state.joining = true;
  send({ type: 'join', username }, { username });
  watchJoin();
  render();
}

let joinTimer = null; // Fires if the join gets no reply

// A server that never answers the join is usually not server.py (on a Mac, port 5000 is AirPlay)
function watchJoin() {
  clearTimeout(joinTimer);
  joinTimer = setTimeout(() => {
    if (state.phase !== 'join' || !state.pending.some((e) => e.type === 'join')) return;
    state.joining = false;
    const address = `${state.host}:${state.port}`;
    disconnect().then(() => {
      state.connectError = `No reply from ${address}. Check that server.py is running on that port. On a Mac, port 5000 is used by AirPlay Receiver, so run the server on another port.`;
      render();
    });
  }, 4000);
}

async function disconnect() {
  try { await postJson('/disconnect', {}); } catch (error) { /* helper already gone */ }
  state.phase = 'connect';
  state.pending = [];
  state.joining = false;
  state.posting = false;
  state.offline = '';
  state.connectNote = '';
  render();
}

function pickBoard(key) {
  state.board = key;
  state.composing = false;
  state.openError = '';
  state.status = null;
  const b = board(key);
  b.unread = 0;
  // Refresh who is here, the same as %users or %groupusers
  if (b.member && !state.offline) send(key === PUBLIC ? { type: 'users' } : { type: 'groupusers', group: key });
  render();
}

function pickPost(id) {
  const b = board(state.board);
  const post = b.posts.get(id);
  if (!post) return;
  b.selected = id;
  post.unseen = false;

  // Summaries have no body, so fetch the full post the same way %message does
  if (post.body === undefined && !state.offline) {
    b.loading = id;
    if (state.board === PUBLIC) send({ type: 'message', id }, { purpose: 'sel', board: state.board });
    else send({ type: 'groupmessage', group: state.board, id }, { purpose: 'sel', board: state.board });
  }
  render();
  // On narrow screens the reader is below the list, so bring it into view
  if (window.innerWidth < 1100) $('reader').scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}

function openById(event) {
  event.preventDefault();
  const raw = $('open-id').value.trim();

  if (!/^\d+$/.test(raw)) { // Same rule the server applies to message IDs
    state.openError = 'Message ID must be a positive integer.';
    render();
    return;
  }
  const id = parseInt(raw, 10);
  state.openError = '';
  if (state.board === PUBLIC) send({ type: 'message', id }, { purpose: 'open' });
  else send({ type: 'groupmessage', group: state.board, id }, { purpose: 'open' });
  render();
}

function openComposer() {
  state.composing = true;
  state.status = null;
  render();
  $('subject').focus();
}

function clearComposer() {
  state.composing = false;
  $('subject').value = '';
  $('body').value = '';
}

function submitPost(event) {
  event.preventDefault();
  if (state.posting || state.offline) return;
  state.posting = true;
  render();
  const subject = $('subject').value;
  const body = $('body').value;
  // The server checks for an empty subject or body and replies with its own error
  if (state.board === PUBLIC) send({ type: 'post', subject, body });
  else send({ type: 'grouppost', group: state.board, subject, body });
}

// ---------- rendering ----------

let lastList = { board: null, ids: new Set() }; // Rows already on screen, so only new ones animate
let lastReaderKey = '';
let lastStatusAt = 0;

// Remembers which control has keyboard focus, so it can be focused again after the page is redrawn
function focusKey() {
  const el = document.activeElement;
  if (!el || !el.closest('#rail, #posts-head, #posts-body, #banner')) return null;
  for (const name of ['board', 'join', 'post', 'action']) {
    if (el.dataset && el.dataset[name] !== undefined) return `[data-${name}="${el.dataset[name]}"]`;
  }
  return null;
}

function render() {
  const refocus = focusKey();
  draw();
  if (refocus) {
    const el = document.querySelector(refocus);
    if (el && !el.disabled) el.focus({ preventScroll: true });
  }
}

function draw() {
  const inApp = state.phase === 'app';
  $('connect').hidden = inApp;
  $('app').hidden = !inApp;
  renderConnect();
  if (!inApp) return;

  const key = state.board;
  const b = board(key);
  $('app').classList.toggle('is-offline', !!state.offline);
  renderRail();
  renderHead(key, b);
  renderBanner();
  renderComposer(key, b);
  renderPosts(key, b);
  renderOpenPanel(b);
  renderReader(key, b);
  renderPeople(key, b);
  renderActivity(key, b);
  for (const el of document.querySelectorAll('.needs-server')) el.disabled = !!state.offline;
}

function renderConnect() {
  const joining = state.phase === 'join';
  $('brand-slot').innerHTML = LOGO + '<span>Bulletin</span>';
  $('connect-title').textContent = joining ? 'Join the board' : 'Connect to a board';
  $('connect-lede').textContent = joining
    ? 'You are connected to the server. Pick a name to join the public board.'
    : 'Enter the address of a running bulletin board server, then pick a name.';
  $('server-fields').hidden = joining;
  $('connect-pill').hidden = !joining;
  $('connect-pill').innerHTML = `<span class="dot"></span><span class="mono">${esc(state.host)}:${esc(state.port)}</span><span class="pill-state">Connected</span>`;
  $('connect-note').hidden = !state.connectNote;
  $('connect-note').innerHTML = state.connectNote ? icon('info') + `<span>${esc(state.connectNote)}</span>` : '';
  $('connect-error').hidden = !state.connectError;
  $('connect-error').innerHTML = state.connectError ? icon('alert') + `<span>${esc(state.connectError)}</span>` : '';
  $('username').classList.toggle('is-invalid', !!state.connectError && joining);
  $('connect-btn').disabled = !state.elsewhere && (state.busy || state.joining || !state.streamReady);
  $('connect-btn').textContent = state.elsewhere ? 'Use it here'
    : !state.streamReady ? 'Starting…'
    : state.busy ? 'Connecting…'
    : state.joining ? 'Joining…'
    : (joining ? 'Join board' : 'Connect and join');
  $('connect-disconnect').disabled = state.joining;
  $('connect-disconnect').hidden = !joining;
  if (state.username && !$('username').value) $('username').value = state.username;
}

function renderRail() {
  const offline = !!state.offline;
  const pub = board(PUBLIC);
  const groupCount = state.groups.filter((g) => board(g.id).member).length;
  const pubEnd = pub.unread && state.board !== PUBLIC
    ? `<span class="badge">${pub.unread}</span>`
    : `<span class="rail-count">${pub.posts.size || ''}</span>`;

  const groups = state.groups.map((g) => {
    const b = board(g.id);
    const on = state.board === g.id;
    const badge = b.member && b.unread && !on ? `<span class="badge" aria-label="${b.unread} new">${b.unread}</span>` : '';
    const lock = b.member ? '' : `<span class="lock" role="img" aria-label="Not joined">${icon('lock', 14)}</span>`;
    const join = b.member ? '' : `<button type="button" class="btn btn-outline btn-sm needs-server" data-join="${g.id}">Join</button>`;
    return `<div class="rail-line">
      <button type="button" class="railrow ${on ? 'is-on' : ''} ${b.member ? 'is-member' : ''}" data-board="${g.id}" ${on ? 'aria-current="page"' : ''}>
        <span class="swatch" style="background:${boardColor(g.id)};opacity:${b.member ? 1 : 0.45}"></span>
        <span class="grow">${esc(g.name)}</span>${badge}${lock}
      </button>${join}</div>`;
  }).join('');

  $('rail').innerHTML = `
    <div class="brand">${LOGO}<span>Bulletin</span></div>
    <div class="server-pill ${offline ? 'is-off' : ''}"><span class="dot"></span><span class="mono">${esc(state.host)}:${esc(state.port)}</span><span class="pill-state">${offline ? 'Offline' : 'Connected'}</span></div>
    <div class="rail-group">
      <span class="rail-label">Board</span>
      <button type="button" class="railrow is-member ${state.board === PUBLIC ? 'is-on' : ''}" data-board="0" ${state.board === PUBLIC ? 'aria-current="page"' : ''}>
        <span style="color:${PUBLIC_COLOR};display:inline-flex">${icon('globe')}</span><span class="grow">Public board</span>${pubEnd}
      </button>
    </div>
    <div class="rail-group">
      <span class="rail-label">Groups</span>
      ${groups}
    </div>
    <div class="rail-spacer"></div>
    <div class="me">
      ${avatar(state.username, 'avatar-sm')}
      <div class="me-text grow"><span class="me-name">${esc(state.username)}</span><span class="me-sub">${groupCount ? `on the board · ${groupCount} group${groupCount > 1 ? 's' : ''}` : 'on the board'}</span></div>
      <button type="button" class="btn btn-ghost btn-sm needs-server" data-action="leave-board" title="Leave the public board but stay connected">${icon('logout', 15)}Leave</button>
    </div>
    <button type="button" class="btn btn-ghost btn-sm btn-full" data-action="disconnect">${icon('power', 15)}Disconnect</button>`;
}

function renderHead(key, b) {
  const scope = key === PUBLIC
    ? 'Everyone connected to this server can read these posts.'
    : (b.member ? 'Private group · only members see members and posts' : 'Private group · you are not a member');
  const leave = key !== PUBLIC && b.member
    ? `<button type="button" class="btn btn-outline needs-server" data-action="leave-group">Leave group</button>` : '';
  $('posts-head').innerHTML = `<div class="posts-head">
    <div class="posts-title">
      <div class="posts-title-row"><span class="swatch swatch-lg" style="background:${boardColor(key)}"></span><h1>${esc(boardName(key))}</h1></div>
      <span class="scope">${scope}</span>
    </div>${leave}</div>`;
}

function renderBanner() {
  if (state.offline) {
    $('banner').innerHTML = `<div class="offline" role="alert"><span class="grow">${icon('alert')}${esc(state.offline)}</span>
      <button type="button" class="btn btn-primary btn-sm" data-action="reconnect">Reconnect</button></div>`;
    lastStatusAt = 0;
    return;
  }
  if (!state.status) { $('banner').innerHTML = ''; return; }
  const fresh = state.status.at !== lastStatusAt; // Animate a message only when it first appears
  lastStatusAt = state.status.at;
  const ok = state.status.kind === 'ok';
  $('banner').innerHTML = `<div role="status" class="status ${ok ? 'status-ok' : 'status-err'} ${fresh ? 'swap' : ''}">${fresh ? icon(ok ? 'ok' : 'alert', 16, 2) : icon(ok ? 'ok' : 'alert', 16, 2).replace(/class="draw" /g, '')}<span>${esc(state.status.text)}</span></div>`;
}

function renderComposer(key, b) {
  const name = boardName(key);
  const show = b.member && !state.offline;
  $('compose-bar').hidden = !show || state.composing;
  $('composer').hidden = !show || !state.composing;
  $('compose-avatar').outerHTML = avatar(state.username, 'avatar-sm').replace('<span class="avatar', '<span id="compose-avatar" class="avatar');
  $('compose-hint').textContent = key === PUBLIC ? 'Write a post for everyone on the board…' : `Write to ${name} members…`;
  $('compose-go').innerHTML = icon('plus', 15, 2.2) + 'New post';
  $('body').placeholder = key === PUBLIC ? 'Visible to everyone on the board' : `Visible to ${name} members only`;
  $('composer-audience').innerHTML = icon(key === PUBLIC ? 'globe' : 'lock', 14) + (key === PUBLIC ? 'Everyone on the server' : `${esc(name)} members only`);
  $('composer-send').innerHTML = icon('send', 15, 2) + (state.posting ? 'Posting…' : `Post to ${esc(name)}`);
  $('composer-send').disabled = state.posting;
}

function renderPosts(key, b) {
  const name = boardName(key);

  if (!b.member) {
    $('posts-body').innerHTML = `<div class="locked swap">
      <span class="locked-icon">${icon('lock', 22, 1.8)}</span>
      <h2>${esc(name)} is private</h2>
      <p>Its members and posts are only visible inside the group. Join to see who is here and the 2 latest posts.</p>
      <button type="button" class="btn btn-primary needs-server" data-join="${key}">Join ${esc(name)}</button></div>`;
    lastList = { board: key, ids: new Set() };
    return;
  }

  const posts = [...b.posts.values()].sort((a, c) => c.id - a.id);
  if (!posts.length) {
    $('posts-body').innerHTML = key === PUBLIC
      ? `<div class="empty"><strong>No posts yet</strong><span>Start the board with New post. Everyone connected will see it.</span></div>`
      : `<div class="empty"><strong>No posts in ${esc(name)} yet</strong><span>Anything you post here is seen only by ${esc(name)} members. Start with New post.</span></div>`;
    lastList = { board: key, ids: new Set() };
    return;
  }

  const animate = lastList.board === key; // Switching boards shouldn't animate every row
  const rows = posts.map((p) => {
    const entering = animate && !lastList.ids.has(p.id);
    const on = b.selected === p.id;
    return `<li><button type="button" class="postrow ${on ? 'is-on' : ''} ${entering ? 'is-entering' : ''}" data-post="${p.id}" ${on ? 'aria-current="true"' : ''}>
      ${avatar(p.sender)}
      <span class="post-main"><span class="post-subject">${esc(p.subject)}</span><span class="post-meta">${esc(p.sender)} · <span class="num">${shortTime(p.post_date)}</span></span></span>
      <span class="post-end">${p.unseen ? '<span class="tag-new">New</span>' : ''}<span class="mono post-id">#${p.id}</span></span>
    </button></li>`;
  }).join('');
  $('posts-body').innerHTML = `<ul class="post-list">${rows}</ul>`;
  lastList = { board: key, ids: new Set(posts.map((p) => p.id)) };
}

function renderOpenPanel(b) {
  $('open-panel').hidden = !b.member;
  $('open-error').hidden = !state.openError;
  $('open-error').textContent = state.openError;
  $('open-box').classList.toggle('is-invalid', !!state.openError);
}

function renderReader(key, b) {
  const name = boardName(key);
  let html;
  let readerKey;

  if (!b.member) {
    readerKey = 'locked' + key;
    html = `<div class="reader-empty"><strong>Members only</strong>Posts in ${esc(name)} are only sent to its members.</div>`;
  } else if (b.loading !== null) {
    readerKey = 'loading' + key + ':' + b.loading;
    html = `<div class="reader-card" aria-busy="true"><span class="reader-stamp mono">Fetching message #${b.loading} from the server…</span>
      <div class="skeleton"><i style="width:70%;height:26px"></i><i style="width:40%"></i><i></i><i style="width:85%"></i></div></div>`;
  } else {
    const post = b.selected !== null ? b.posts.get(b.selected) : null;
    if (post && post.body !== undefined) {
      readerKey = 'post' + key + ':' + post.id;
      const visibility = key === PUBLIC
        ? 'Posted to the public board. Everyone on the server can read it.'
        : `Posted in ${esc(name)}. Only its members can read it.`;
      html = `<article class="reader-card ${readerKey !== lastReaderKey ? 'swap' : ''}">
        <div class="reader-meta"><span class="chip"><span class="swatch swatch-sm" style="background:${boardColor(key)}"></span>${esc(name)}</span>
          <span class="reader-stamp mono">#${post.id} · ${esc(post.post_date)}</span></div>
        <h2>${esc(post.subject)}</h2>
        <div class="byline">${avatar(post.sender, 'avatar-lg')}<div class="byline-text"><strong>${esc(post.sender)}</strong><span class="num">${prettyDate(post.post_date)}</span></div></div>
        <p class="reader-body">${esc(post.body)}</p>
        <div class="privacy">${icon(key === PUBLIC ? 'globe' : 'lock', 15)}${visibility}</div>
      </article>`;
    } else {
      readerKey = 'empty' + key;
      html = `<div class="reader-empty"><strong>Pick a post to read it here</strong>The list shows summaries. The full message is fetched from the server when you open it.</div>`;
    }
  }
  $('reader').innerHTML = html;
  lastReaderKey = readerKey;
}

function renderPeople(key, b) {
  if (!b.member) {
    $('people').innerHTML = `<h3>Here now</h3><p class="side-quiet">Hidden until you join.</p>`;
    return;
  }
  const names = [...b.members].sort((x, y) => (x === state.username ? -1 : y === state.username ? 1 : x.localeCompare(y)));
  $('people').innerHTML = `<h3>Here now <span class="num">${names.length}</span></h3>` + names.map((n) =>
    `<div class="person">${avatar(n, 'avatar-sm', !state.offline)}<span class="person-name">${esc(n)}</span>${n === state.username ? '<span class="person-note">you</span>' : ''}</div>`).join('');
}

function renderActivity(key, b) {
  if (!b.member) {
    $('activity').innerHTML = `<h3>Activity</h3><p class="side-quiet">Activity in ${esc(boardName(key))} is visible to members only.</p>`;
    return;
  }
  if (!b.activity.length) {
    $('activity').innerHTML = `<h3>Activity</h3><p class="side-quiet">Joins, leaves and new posts show up here as they happen.</p>`;
    return;
  }
  const icons = { post: 'pencil', join: 'plus', leave: 'minus' };
  $('activity').innerHTML = `<h3>Activity</h3><ol class="timeline">` + b.activity.map((a) =>
    `<li><span class="tl-icon tl-${a.kind}">${icon(icons[a.kind], 12, 2.4)}</span><span class="tl-text">${esc(a.text)}</span><span class="tl-time mono">${a.time}</span></li>`).join('') + `</ol>`;
}

// ---------- wiring ----------

document.addEventListener('click', (event) => {
  const target = event.target.closest('[data-board],[data-join],[data-post],[data-action]');
  if (!target || target.disabled) return;

  if (target.dataset.join) { send({ type: 'groupjoin', group: Number(target.dataset.join) }); return; }
  if (target.dataset.board) { pickBoard(Number(target.dataset.board)); return; }
  if (target.dataset.post) { pickPost(Number(target.dataset.post)); return; }

  switch (target.dataset.action) {
    case 'leave-board': send({ type: 'leave' }); break;
    case 'leave-group': send({ type: 'groupleave', group: state.board }); break;
    case 'disconnect': disconnect(); break;
    case 'reconnect':
      state.phase = 'connect';
      state.offline = '';
      state.connectError = '';
      render();
      $('username').focus();
      break;
  }
});

$('connect-form').addEventListener('submit', onConnectSubmit);
$('connect-disconnect').addEventListener('click', disconnect);
$('compose-bar').addEventListener('click', openComposer);
$('composer').addEventListener('submit', submitPost);
$('composer-cancel').addEventListener('click', () => { state.composing = false; render(); $('compose-bar').focus(); });
$('open-panel').addEventListener('submit', openById);
$('open-id').addEventListener('input', () => { if (state.openError) { state.openError = ''; render(); } });
$('subject').addEventListener('keydown', (event) => { if (event.key === 'Enter') { event.preventDefault(); $('body').focus(); } });
$('composer').addEventListener('keydown', (event) => {
  if (event.key === 'Escape') $('composer-cancel').click();
  if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) submitPost(event); // Cmd/Ctrl+Enter posts
});

// Server messages arrive through gui_client.py as server-sent events
let events = null;

function openEvents(path) {
  events = new EventSource(path);
  events.onmessage = (event) => {
    let message;
    try { message = JSON.parse(event.data); } catch (error) { return; }
    handleMessage(message);
    render();
  };
  events.onopen = () => { state.streamReady = true; render(); };
  events.onerror = () => {
    if (events.readyState !== EventSource.OPEN && state.phase !== 'connect') {
      lostConnection('The GUI helper (gui_client.py) stopped. Start it again, then reconnect.');
    }
  };
}

// Moves the app from another tab to this one
function useHere() {
  state.elsewhere = false;
  state.connectError = '';
  render();
  openEvents('/events/here');
}

openEvents('/events');

render();
$('username').focus();
