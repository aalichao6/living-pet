import { apiGet, apiPost, confirmModal, esc, toast } from '../api.js';

const RISK_META = {
  standard: { label: '标准能力', cls: 'badge-ok' },
  budget: { label: '费用敏感', cls: 'badge-pin' },
  external: { label: '外部平台', cls: 'badge-primary' },
  high_privilege: { label: '高权限本机', cls: 'badge-retired' },
};

export async function renderPlugins(root, ctx) {
  const data = await apiGet('/api/plugins');
  let selectedCat = '';
  let keyword = '';

  const catButtons = [
    `<button class="tab-btn active" data-cat="">全部 (${data.total})</button>`,
    ...Object.entries(data.categories || {}).map(([k, lbl]) => {
      const cnt = (data.plugins || []).filter((p) => p.category === k).length;
      return `<button class="tab-btn" data-cat="${esc(k)}">${esc(lbl)} (${cnt})</button>`;
    }),
  ].join('');

  root.innerHTML = `
    <div class="page-head">
      <div>
        <h1>全量 36 插件管理矩阵</h1>
        <p>集中浏览全部插件能力、开关高权限本机工具（含二次安全确认）并支持单插件串行热重载。</p>
      </div>
      <div class="field" style="margin:0;width:240px;">
        <input id="plugSearch" type="search" placeholder="搜索插件名或功能…" />
      </div>
    </div>

    <div class="tabs" id="plugCatTabs">${catButtons}</div>
    <div class="plugin-grid" id="plugGrid"></div>
  `;

  const renderGrid = () => {
    const q = keyword.toLowerCase();
    const list = (data.plugins || []).filter((p) => {
      if (selectedCat && p.category !== selectedCat) return false;
      if (q && !`${p.name} ${p.title} ${p.summary}`.toLowerCase().includes(q)) return false;
      return true;
    });

    const grid = root.querySelector('#plugGrid');
    grid.innerHTML = list.map((p) => {
      const r = RISK_META[p.risk] || RISK_META.standard;
      return `
        <article class="plugin-card">
          <div>
            <div class="plugin-card-head">
              <div>
                <strong>${esc(p.title)}</strong>
                <div class="mono" style="font-size:11.5px;color:var(--muted);">${esc(p.name)} · v${esc(p.version)}</div>
              </div>
              <span class="badge ${r.cls}">${r.label}</span>
            </div>
            <p style="margin-top:8px;">${esc(p.summary)}</p>
          </div>
          <div class="plugin-card-foot">
            <div>
              ${p.toggleable
                ? `<label style="display:inline-flex;align-items:center;gap:8px;font-size:12.5px;cursor:pointer;">
                    <span class="switch">
                      <input type="checkbox" class="plug-toggle" data-name="${esc(p.name)}" data-risk="${esc(p.risk)}" ${p.enabled ? 'checked' : ''} />
                      <span class="slider"></span>
                    </span>
                    <span>${p.enabled ? '已开启' : '已关闭'}</span>
                  </label>`
                : `<span class="badge ${p.installed ? 'badge-ok' : ''}">${p.installed ? '随底座启用' : '未安装'}</span>`}
            </div>
            <button class="btn btn-sm btn-ghost act-reload" data-name="${esc(p.name)}">热重载</button>
          </div>
        </article>
      `;
    }).join('') || '<div style="color:var(--muted);padding:24px;">没有匹配的插件</div>';

    grid.querySelectorAll('.plug-toggle').forEach((chk) => {
      chk.addEventListener('change', async (e) => {
        const name = chk.dataset.name;
        const risk = chk.dataset.risk;
        const next = e.target.checked;

        if (next && (risk === 'high_privilege' || risk === 'budget')) {
          const msg = risk === 'high_privilege'
            ? `插件 ${name} 属于【高权限本机能力】，开启后角色可按白名单访问对应本机资源。\n确认开启吗？`
            : `插件 ${name} 会周期性自动调用大模型 API。\n开启前请确保已设置合理的每日费用上限与前缀缓存友好模型。确认开启吗？`;
          const ok = await confirmModal(`二次确认：开启 ${name}`, msg, '确认开启', true);
          if (!ok) {
            e.target.checked = false;
            return;
          }
        }
        try {
          await apiPost(`/api/plugins/${encodeURIComponent(name)}/toggle`, { enabled: next });
          toast(`${name} 已${next ? '开启' : '关闭'}`, 'ok');
          await ctx.refreshTopbar();
          await renderPlugins(root, ctx);
        } catch (err) {
          e.target.checked = !next;
          toast(err.message, 'danger');
        }
      });
    });

    grid.querySelectorAll('.act-reload').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const name = btn.dataset.name;
        btn.disabled = true;
        try {
          const res = await apiPost(`/api/plugins/${encodeURIComponent(name)}/reload`, {});
          toast(res.message || `${name} 热重载完成`, res.ok ? 'ok' : 'warn');
        } catch (err) {
          toast(err.message, 'danger');
        } finally {
          btn.disabled = false;
        }
      });
    });
  };

  root.querySelectorAll('#plugCatTabs .tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      selectedCat = btn.dataset.cat;
      root.querySelectorAll('#plugCatTabs .tab-btn').forEach((b) => b.classList.toggle('active', b === btn));
      renderGrid();
    });
  });

  root.querySelector('#plugSearch').addEventListener('input', (e) => {
    keyword = e.target.value.trim();
    renderGrid();
  });

  renderGrid();
}
