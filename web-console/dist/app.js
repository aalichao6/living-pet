import { apiGet, apiPost, confirmModal, ensureSession, toast } from './api.js';
import { renderOverview } from './views/overview.js';
import { renderPersonaStudio, renderSettings } from './views/settings.js';
import { renderMemoryHub } from './views/memory.js';
import { renderCreativeHub, renderRoomWardrobe } from './views/creative.js';
import { renderPlugins } from './views/plugins.js';

let currentRoute = 'overview';
let panicActive = false;

const ROUTES = {
  overview: renderOverview,
  settings: renderSettings,
  persona: renderPersonaStudio,
  memory: renderMemoryHub,
  room: renderRoomWardrobe,
  creative: renderCreativeHub,
  plugins: renderPlugins,
};

function initTheme() {
  const saved = localStorage.getItem('lp-theme');
  const preferDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  const theme = saved || (preferDark ? 'dark' : 'light');
  applyTheme(theme);
}

function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('lp-theme', theme);
  const btn = document.getElementById('btnTheme');
  if (btn) btn.textContent = theme === 'dark' ? '浅色模式' : '深色模式';
}

function applyOverviewToHeader(data) {
  const brand = document.getElementById('brandName');
  if (brand && data.identity?.bot_name) brand.textContent = data.identity.bot_name;

  const pills = document.getElementById('portPills');
  if (pills && data.ports) {
    const p = data.ports;
    pills.innerHTML = [
      ['AstrBot', p.astrbot],
      ['OneBot', p.onebot],
      ['房间', p.room],
    ].map(([lbl, info]) => `<span class="status-pill ${info.online ? 'online' : ''}" title="127.0.0.1:${info.port}"><i class="dot"></i>${lbl}</span>`).join('');
  }

  const spendChip = document.getElementById('topSpendChip');
  const cacheChip = document.getElementById('topCacheChip');
  const m = data.meter?.today || {};
  const budget = Number(data.guard?.daily_budget_cny || 0);
  if (spendChip) {
    spendChip.textContent = `今日 ¥${Number(m.est_cost_cny || 0).toFixed(2)} / ¥${budget.toFixed(2)}`;
    spendChip.className = `chip mono ${budget > 0 && m.est_cost_cny >= budget ? 'danger' : ''}`;
  }
  if (cacheChip) {
    const hr = m.cache_hit_rate;
    cacheChip.textContent = hr === null || hr === undefined ? '缓存 --' : `缓存 ${(hr * 100).toFixed(1)}%`;
    cacheChip.className = `chip mono ${hr === null || hr === undefined ? '' : hr >= 0.65 ? 'ok' : hr >= 0.30 ? 'warn' : 'danger'}`;
  }

  panicActive = Boolean(data.guard?.panic_stop);
  const banner = document.getElementById('panicBanner');
  const btnPanic = document.getElementById('btnPanic');
  if (banner) banner.hidden = !panicActive;
  if (btnPanic) {
    btnPanic.textContent = panicActive ? '急停中 · 点击恢复' : '一键急停';
    btnPanic.className = `btn btn-sm ${panicActive ? 'btn-primary' : 'btn-danger'}`;
  }
}

async function refreshTopbar() {
  try {
    const data = await apiGet('/api/overview');
    applyOverviewToHeader(data);
  } catch (_) {
    // Non-fatal on background refresh
  }
}

const ctx = { applyOverviewToHeader, refreshTopbar };

async function navigate(route) {
  currentRoute = ROUTES[route] ? route : 'overview';
  document.querySelectorAll('#sidebarNav .nav-item').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.route === currentRoute);
  });
  const root = document.getElementById('viewRoot');
  root.innerHTML = '<div class="loading-box">加载视图中…</div>';
  try {
    await ROUTES[currentRoute](root, ctx);
  } catch (err) {
    root.innerHTML = `<div class="alert alert-danger">加载失败：${err.message}</div>`;
  }
}

async function handlePanicToggle(forceResume = false) {
  const nextActive = forceResume ? false : !panicActive;
  if (nextActive) {
    const ok = await confirmModal(
      '触发一键急停（Panic Stop）',
      '将立即中止并关闭所有自主时间（own_time）与心跳（heartbeat）任务，防止继续消耗 API 额度。\n正常前台对话不受影响。',
      '立即急停',
      true,
    );
    if (!ok) return;
  }
  try {
    const res = await apiPost('/api/panic-stop', { active: nextActive });
    if (res.overview) applyOverviewToHeader(res.overview);
    toast(nextActive ? '已触发一键急停！所有后台自主循环已暂停' : '已解除急停状态（需手动重新开启自主时间）', nextActive ? 'danger' : 'ok');
    if (currentRoute === 'overview') await navigate('overview');
  } catch (err) {
    toast(err.message, 'danger');
  }
}

async function boot() {
  initTheme();
  document.getElementById('btnTheme').addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme');
    applyTheme(cur === 'dark' ? 'light' : 'dark');
  });
  document.getElementById('btnRefresh').addEventListener('click', () => navigate(currentRoute));
  document.getElementById('btnPanic').addEventListener('click', () => handlePanicToggle(false));
  document.getElementById('btnResumePanic').addEventListener('click', () => handlePanicToggle(true));

  document.querySelectorAll('#sidebarNav .nav-item').forEach((btn) => {
    btn.addEventListener('click', () => navigate(btn.dataset.route));
  });

  try {
    await ensureSession();
    await refreshTopbar();
    await navigate('overview');
  } catch (err) {
    document.getElementById('viewRoot').innerHTML = `<div class="alert alert-danger">无法连接本地控制台：${err.message}</div>`;
  }
}

boot();
