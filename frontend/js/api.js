const API_BASE = '';

async function handleResponse(res) {
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}

async function apiGet(path) {
  const res = await fetch(API_BASE + path);
  return handleResponse(res);
}

async function apiPost(path, body) {
  const res = await fetch(API_BASE + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  return handleResponse(res);
}

async function apiPut(path, body) {
  const res = await fetch(API_BASE + path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  return handleResponse(res);
}

async function apiDelete(path) {
  const res = await fetch(API_BASE + path, { method: 'DELETE' });
  return handleResponse(res);
}

// ---- Admin-authenticated variants (send the bearer token from localStorage) ----

function adminHeaders() {
  const token = localStorage.getItem('adminToken');
  return { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (token || '') };
}

async function adminPost(path, body) {
  const res = await fetch(API_BASE + path, { method: 'POST', headers: adminHeaders(), body: JSON.stringify(body) });
  return handleResponse(res);
}

async function adminPut(path, body) {
  const res = await fetch(API_BASE + path, { method: 'PUT', headers: adminHeaders(), body: JSON.stringify(body) });
  return handleResponse(res);
}

async function adminDelete(path) {
  const res = await fetch(API_BASE + path, { method: 'DELETE', headers: adminHeaders() });
  return handleResponse(res);
}

function requireAdmin() {
  if (!localStorage.getItem('adminToken')) {
    window.location.href = 'admin-login.html';
  }
}

function requireStudent() {
  if (!localStorage.getItem('student')) {
    window.location.href = 'index.html';
  }
  return JSON.parse(localStorage.getItem('student'));
}

function timeAgo(dateStr) {
  const days = Math.ceil((new Date(dateStr) - new Date()) / (1000 * 60 * 60 * 24));
  if (days < 0) return 'Closed';
  if (days === 0) return 'Closes today';
  if (days === 1) return '1 day left';
  return days + ' days left';
}

function monthShort(dateStr) {
  return new Date(dateStr).toLocaleString('en-US', { month: 'short' }).toUpperCase();
}

function dayNum(dateStr) {
  return new Date(dateStr).getDate();
}
