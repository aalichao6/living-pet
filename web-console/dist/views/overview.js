import { apiGet, apiPost, confirmModal, esc, toast } from '../api.js';

function fmtRate(rate) {
  if (rate === null || rate === undefined) return '暂无长上下文记录';
  return `${(rate * 100).toFixed(1)}%`;
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString('zh-CN');
}

export async function renderOverview(root, ctx) {
  const data = await apiGet('/api/overview');
  ctx.applyOverviewToHeader(data);

  const g = data.guard;
  const m = data.meter.today;
  const budget = Number(g.daily_budget_cny || 0);
  const spendPct = budget > 0 ? Math.min(100, (m.cost_cny || m.est_cost_cny || 0) / budget * 100) : 0;
  const spendBarCls = spendPct >= 90 ? 'danger' : spendPct >= 65 ? 'warn' : '';
  const hitRate = m.cache_hit_rate;
  const hitTone = hitRate === null || hitRate === undefined ? '' : hitRate >= 0.65 ? 'ok' : hitRate >= 0.30 ? 'warn' : 'danger';

  const pre = data.preflight || {};
  const preAlertCls = pre.level === 'high_risk' ? 'alert-danger' : pre.level === 'caution' ? 'alert-warn' : 'alert-ok';

  const entryRows = Object.entries(m.by_entry || {}).map(([k, v]) => {
    const tot = v.hit + v.miss;
    const hr = tot ? `${((v.hit / tot) * 100).toFixed(1)}%` : '--';
    return `<tr>
      <td class="mono">${esc(k)}</td>
      <td class="mono">${v.attempts}</td>
      <td class="mono">${fmtNum(v.hit)}</td>
      <td class="mono">${fmtNum(v.miss)}</td>
      <td class="mono">${hr}</td>
      <td class="mono">¥${Number(v.cost_cny || 0).toFixed(4)}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="6" style="color:var(--muted);text-align:center;">今日暂无 LLM 调用计量记录</td></tr>';

  const days = data.meter.recent_days || [];
  const maxCost = Math.max(0.01, ...days.map((d) => Number(d.est_cost_cny || 0)));
  const trendBars = days.length
    ? days.map((d) => {
        const h = Math.max(6, Math.round((Number(d.est_cost_cny || 0) / maxCost) * 78));
        return `<div class="bar-col" title="${esc(d.day)}：¥${Number(d.est_cost_cny).toFixed(4)} (${d.attempts}次)">
          <span class="mono" style="font-size:11px;">¥${Number(d.est_cost_cny).toFixed(2)}</span>
          <div class="bar-fill" style="height:${h}px;"></div>
          <span class="bar-lbl">${esc(d.day.slice(5))}</span>
        </div>`;
      }).join('')
    : '<div style="color:var(--muted);font-size:13px;">运行后将按天统计 ds_meter 真实消耗趋势</div>';

  root.innerHTML = `
    <div class="page-head">
      <div>
        <h1>总览与费用防护</h1>
        <p>${esc(data.identity.bot_name)} 的实时状态、自主时间安全档与 Prefix Cache 账单护栏（本地时间 ${esc(data.now)}）</p>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <span class="badge ${g.is_active_hour ? 'badge-ok' : 'badge-pin'}">${g.is_active_hour ? '当前在活跃时段' : '当前在夜间静默时段'}</span>
        <span class="badge badge-primary">已集成 ${data.counts.plugins} 插件</span>
      </div>
    </div>

    <div class="grid grid-4" style="margin-bottom:16px;">
      <div class="card">
        <div class="kpi-label">今日预估费用 / 预算上限</div>
        <div class="kpi-val mono">¥${Number(m.est_cost_cny || 0).toFixed(3)}</div>
        <div class="kpi-hint mono">上限 ¥${budget.toFixed(2)} · 尝试 ${m.attempts} 次</div>
        <div class="progress ${spendBarCls}"><i style="width:${spendPct.toFixed(1)}%"></i></div>
      </div>
      <div class="card">
        <div class="kpi-label">Prefix Cache 命中率</div>
        <div class="kpi-val mono" style="${hitTone === 'danger' ? 'color:var(--danger)' : hitTone === 'ok' ? 'color:var(--ok)' : ''}">${fmtRate(hitRate)}</div>
        <div class="kpi-hint mono">命中 ${fmtNum(m.hit_tokens)} / 未命中 ${fmtNum(m.miss_tokens)}</div>
      </div>
      <div class="card">
        <div class="kpi-label">长期记忆 / 日记</div>
        <div class="kpi-val mono">${data.counts.memories} / ${data.counts.diaries}</div>
        <div class="kpi-hint">画册 ${data.counts.album} 幅 · 素材库 ${data.counts.materials} 份</div>
      </div>
      <div class="card">
        <div class="kpi-label">缓存断崖自动熔断</div>
        <div class="kpi-val" style="font-size:18px;color:${g.cache_cliff_tripped ? 'var(--danger)' : 'var(--ok)'}">${g.cache_cliff_tripped ? '已触发暂停' : '正常护航'}</div>
        <div class="kpi-hint">连续 5 次长请求 &lt;30% 自动暂停自主时间</div>
      </div>
    </div>

    <div class="grid grid-2">
      <section class="card">
        <div class="card-title">
          <span>自主生活与防爆单护栏</span>
          <span class="badge ${g.own_time_enabled ? 'badge-ok' : ''}">${g.own_time_enabled ? '自主模式已开' : '新装安全休眠档'}</span>
        </div>
        <p class="card-sub">开启自主时间前建议确认主模型支持 Prefix Cache，并设置合理的每日预算上限与夜间静默时段。</p>

        <div class="toggle-row">
          <div class="toggle-info">
            <strong>自主时间（own_time）总开关</strong>
            <span>当前门控状态：${esc(g.own_time_gate_reason)}</span>
          </div>
          <label class="switch">
            <input type="checkbox" id="swOwnTime" ${g.own_time_enabled ? 'checked' : ''} />
            <span class="slider"></span>
          </label>
        </div>

        <div class="toggle-row">
          <div class="toggle-info">
            <strong>主动问候心跳（heartbeat）</strong>
            <span>当前门控状态：${esc(g.heartbeat_gate_reason)}</span>
          </div>
          <label class="switch">
            <input type="checkbox" id="swHeartbeat" ${g.heartbeat_enabled ? 'checked' : ''} />
            <span class="slider"></span>
          </label>
        </div>

        <div class="grid grid-3" style="margin-top:14px;">
          <div class="field">
            <label for="inQuietStart">静默开始 (HH:MM)</label>
            <input id="inQuietStart" type="text" class="mono" value="${esc((g.quiet_hours || ['00:00', '08:00'])[0])}" />
          </div>
          <div class="field">
            <label for="inQuietEnd">静默结束 (HH:MM)</label>
            <input id="inQuietEnd" type="text" class="mono" value="${esc((g.quiet_hours || ['00:00', '08:00'])[1])}" />
          </div>
          <div class="field">
            <label for="inDailyBudget">每日费用熔断 (CNY)</label>
            <input id="inDailyBudget" type="number" step="0.5" min="0" class="mono" value="${budget}" />
          </div>
        </div>
        <button id="btnSaveGuard" class="btn btn-primary btn-sm">保存护栏参数</button>
      </section>

      <section class="card">
        <div class="card-title">
          <span>模型前缀缓存预检（Pre-flight）</span>
          <span class="badge">${esc(data.provider.configured ? data.provider.provider_type || '已检测到主源' : '未检测到 cmd_config')}</span>
        </div>
        <div class="alert ${preAlertCls}">
          ${pre.warning ? esc(pre.warning) : '当前接口支持自动前缀缓存，开启自主时间时单日费用可控。'}
        </div>
        <div class="grid grid-2">
          <div class="field">
            <label for="pfBase">API Base URL</label>
            <input id="pfBase" type="text" class="mono" placeholder="https://api.deepseek.com/v1" value="${esc(data.provider.api_base || '')}" />
          </div>
          <div class="field">
            <label for="pfModel">模型名称</label>
            <input id="pfModel" type="text" class="mono" placeholder="deepseek-chat" value="${esc(data.provider.model || '')}" />
          </div>
        </div>
        <button id="btnRunPreflight" class="btn btn-sm">检测该配置风险</button>
        <div id="pfOutput" style="margin-top:12px;"></div>
      </section>
    </div>

    <div class="grid grid-2" style="margin-top:16px;">
      <section class="card">
        <div class="card-title"><span>今日按入口（Entry）Token 与缓存明细</span></div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>入口</th><th>次数</th><th>缓存命中</th><th>未命中</th><th>命中率</th><th>预估费用</th></tr>
            </thead>
            <tbody>${entryRows}</tbody>
          </table>
        </div>
      </section>

      <section class="card">
        <div class="card-title"><span>近 7 天消耗趋势</span></div>
        <div class="bar-chart">${trendBars}</div>
      </section>
    </div>
  `;

  root.querySelector('#swOwnTime').addEventListener('change', async (e) => {
    const next = e.target.checked;
    if (next && pre.level === 'high_risk') {
      const ok = await confirmModal(
        '高费用风险提醒',
        `${pre.warning}\n\n确认仍要开启自主时间（own_time）吗？`,
        '我了解风险并开启',
        true,
      );
      if (!ok) {
        e.target.checked = false;
        return;
      }
    }
    try {
      await apiPost('/api/settings', { autonomy: { own_time_enabled: next } });
      toast(next ? '已开启自主时间（受作息与每日预算保护）' : '已关闭自主时间', 'ok');
      await renderOverview(root, ctx);
    } catch (err) {
      e.target.checked = !next;
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#swHeartbeat').addEventListener('change', async (e) => {
    const next = e.target.checked;
    try {
      await apiPost('/api/settings', { autonomy: { heartbeat_enabled: next } });
      toast(next ? '已开启主动问候心跳' : '已关闭主动问候心跳', 'ok');
      await renderOverview(root, ctx);
    } catch (err) {
      e.target.checked = !next;
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnSaveGuard').addEventListener('click', async () => {
    const qStart = root.querySelector('#inQuietStart').value.trim();
    const qEnd = root.querySelector('#inQuietEnd').value.trim();
    const daily = parseFloat(root.querySelector('#inDailyBudget').value || '5');
    try {
      await apiPost('/api/settings', {
        autonomy: { quiet_hours: [qStart, qEnd], daily_budget_cny: isNaN(daily) ? 5.0 : daily },
      });
      toast('费用与作息护栏已保存并即时生效', 'ok');
      await renderOverview(root, ctx);
    } catch (err) {
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnRunPreflight').addEventListener('click', async () => {
    const api_base = root.querySelector('#pfBase').value.trim();
    const model = root.querySelector('#pfModel').value.trim();
    try {
      const res = await apiPost('/api/preflight', { api_base, model });
      const cls = res.level === 'high_risk' ? 'alert-danger' : res.level === 'caution' ? 'alert-warn' : 'alert-ok';
      root.querySelector('#pfOutput').innerHTML = `<div class="alert ${cls}">${esc(res.warning || '安全：该接口在已知前缀缓存友好列表中。')}</div>`;
    } catch (err) {
      toast(err.message, 'danger');
    }
  });
}
