'use strict';
const el = id => document.getElementById(id);
let csrf = '', current = null;
async function api(path, body) {
  const response = await fetch(path, {method: body ? 'POST' : 'GET', credentials: 'same-origin', headers: body ? {'Content-Type':'application/json','X-CSRF-Token':csrf} : {}, body: body ? JSON.stringify(body) : undefined});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || 'Request failed; reopen the run before retrying.');
  return data;
}
function message(error) { el('message').textContent = error.message; }
async function session() {
  const data = await api('/api/session'); csrf = data.csrf;
  el('identity').textContent = `Signed in as ${data.username}`;
  el('login').hidden = true; el('workspace').hidden = false;
  el('project').replaceChildren(...data.projects.map(project => {const option = document.createElement('option'); option.value = project; option.textContent = project; return option;}));
  await refresh();
}
async function refresh() {
  el('review').hidden = true; current = null; el('runs').replaceChildren();
  if (!el('project').value) { el('message').textContent = 'No authorized projects. Ask the local administrator to check reviewer membership and independent identity.'; return; }
  const runs = await api('/api/runs?project_id='+encodeURIComponent(el('project').value));
  for (const run of runs) {
    const item = document.createElement('li'), button = document.createElement('button');
    button.textContent = `${run.run_id} — ${run.status}`;
    button.onclick = () => open(run).catch(message); item.append(button); el('runs').append(item);
  }
  if (!runs.length) el('message').textContent = 'No scoped runs yet. Manually dispatch an authorized issue through Windmill.';
}
async function open(run) {
  const {project_id,run_id,thread_id} = run;
  current = await api('/api/views', {project_id,run_id,thread_id});
  el('artifact').textContent = JSON.stringify({state:current.state, scope:current.scope}, null, 2);
  el('binding').textContent = JSON.stringify(current.view, null, 2);
  el('outcome').textContent = current.state.status;
  el('approve').disabled = el('reject').disabled = !current.view;
  el('review').hidden = false; el('message').textContent = '';
}
async function decide(decision) {
  if (!current?.view) return;
  el('approve').disabled = el('reject').disabled = true;
  try {
    const result = await api('/api/decisions', {view_id:current.view.view_id, decision});
    current.view = null;
    el('outcome').textContent = `${result.state.status}. Approval ID: ${result.approval_id}. Execution and writes remain disabled.`;
    el('artifact').textContent = JSON.stringify({state:result.state,scope:current.scope},null,2);
  } catch (error) { current.view = null; message(error); el('outcome').textContent = 'No automatic retry. Refresh and reopen the run to inspect persisted state.'; }
}
el('login').onsubmit = async event => { event.preventDefault(); try {const result = await api('/api/login',{username:el('username').value,password:el('password').value}); el('password').value = ''; csrf = result.csrf; el('message').textContent = ''; await session();} catch (error) {el('password').value = ''; message(error);} };
el('logout').onclick = async () => {try {await api('/api/logout',{}); location.reload();} catch (error) {message(error);} };
el('refresh').onclick = () => refresh().catch(message);
el('project').onchange = () => refresh().catch(message);
el('approve').onclick = () => decide('approve').catch(message);
el('reject').onclick = () => decide('reject').catch(message);
session().catch(() => {el('login').hidden = false; el('workspace').hidden = true;});
