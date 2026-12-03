import { apiGet, apiPost, apiUpload, confirmModal, copyText, DSH_BATCH_IMPORT_PROMPT, esc, toast } from '../api.js';

const KIND_LABELS = { rule: '规矩', fact: '事实', lesson: '教训', event: '事件', state: '状态' };

export async function renderMemoryHub(root) {
  let activeTab = 'longterm';

  root.innerHTML = `
    <div class="page-head">
      <div>
        <h1>三层记忆、识海星图与存档备份</h1>
        <p>可视化维护长期记忆账本、检视 48 小时当日记忆流水、游览 WebGL 识海星图并一键导出/恢复完整存档。</p>
      </div>
    </div>
    <div class="tabs" id="memTabs">
      <button class="tab-btn active" data-tab="longterm">长期记忆账本</button>
      <button class="tab-btn" data-tab="day">48h 当日记忆流水</button>
      <button class="tab-btn" data-tab="starsea">识海星图 (WebGL)</button>
      <button class="tab-btn" data-tab="backup">一键备份与恢复</button>
    </div>
    <div id="memTabBody"></div>
  `;

  const body = root.querySelector('#memTabBody');
  const switchTab = async (tab) => {
    activeTab = tab;
    root.querySelectorAll('#memTabs .tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
    body.innerHTML = '<div class="loading-box">加载中…</div>';
    if (tab === 'longterm') await renderLongTerm(body);
    else if (tab === 'day') await renderDayMemory(body);
    else if (tab === 'starsea') await renderStarsea(body);
    else if (tab === 'backup') await renderBackups(body);
  };

  root.querySelectorAll('#memTabs .tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  await switchTab(activeTab);
}

async function renderLongTerm(container) {
  const filters = { q: '', kind: '', status: '', pin: false };

  container.innerHTML = `
    <div class="alert alert-info" style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
      <div>
        <strong>批量导入大量旧记忆 / 聊天记录？</strong>
        <span>别直接粘贴几万字原文打爆上下文！把一键提示词发给 DSH，它会自动读取 <code class="mono">docs/MEMORY_SPEC.md</code> 规范并安全分流注入。</span>
      </div>
      <button id="btnCopyDshMem" class="btn btn-primary btn-sm" type="button">一键复制 DSH 导入指令</button>
    </div>

    <div class="grid grid-2" style="margin-bottom:16px;">
      <section class="card">
        <div class="card-title"><span>手动注入新记忆</span></div>
        <div class="field">
          <label>记忆内容（一句话，≤200 字）</label>
          <input id="injText" type="text" placeholder="例如：主人习惯晚上 11 点后听轻音乐写代码" />
        </div>
        <div class="grid grid-3">
          <div class="field">
            <label>类别</label>
            <select id="injKind">
              <option value="fact">fact（事实）</option>
              <option value="rule">rule（规矩）</option>
              <option value="event">event（事件）</option>
              <option value="lesson">lesson（教训）</option>
              <option value="state">state（状态）</option>
            </select>
          </div>
          <div class="field"><label>标签（逗号分隔）</label><input id="injTags" type="text" placeholder="偏好,作息" /></div>
          <div class="field"><label>来源说话人（可选）</label><input id="injWho" type="text" placeholder="默认主人" /></div>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;">
          <label style="display:inline-flex;align-items:center;gap:6px;font-size:13px;">
            <input id="injPin" type="checkbox" /> 直接钉住（Pin，不参与衰减）
          </label>
          <button id="btnInject" class="btn btn-primary btn-sm">写入记忆账本</button>
        </div>
      </section>

      <section class="card">
        <div class="card-title"><span>每日手记（Handnote）</span><span class="badge mono" id="hnDate">--</span></div>
        <div class="field"><label>今天最重的一件事</label><input id="hnMost" type="text" maxlength="80" /></div>
        <div class="grid grid-2">
          <div class="field"><label>当时的心情</label><input id="hnFelt" type="text" maxlength="80" /></div>
          <div class="field"><label>明天要做什么</label><input id="hnTomorrow" type="text" maxlength="80" /></div>
        </div>
        <button id="btnSaveHandnote" class="btn btn-sm">更新手记</button>
      </section>
    </div>

    <section class="card">
      <div class="card-title">
        <span>长期记忆列表</span>
        <span class="mono badge" id="memStatsBadge">加载中</span>
      </div>
      <div class="grid grid-4" style="margin-bottom:12px;">
        <div class="field" style="margin:0;"><input id="fMemQ" type="search" placeholder="搜索内容、标签、原话…" /></div>
        <div class="field" style="margin:0;">
          <select id="fMemKind">
            <option value="">全部类型</option>
            <option value="rule">规矩 (rule)</option>
            <option value="fact">事实 (fact)</option>
            <option value="lesson">教训 (lesson)</option>
            <option value="event">事件 (event)</option>
            <option value="state">状态 (state)</option>
          </select>
        </div>
        <div class="field" style="margin:0;">
          <select id="fMemStatus">
            <option value="">全部状态</option>
            <option value="active">仅有效</option>
            <option value="retired">已作废冲销</option>
          </select>
        </div>
        <div style="display:flex;align-items:center;gap:10px;">
          <label style="display:inline-flex;align-items:center;gap:6px;font-size:13px;"><input id="fMemPin" type="checkbox" /> 仅看钉住</label>
          <button id="btnMemSearch" class="btn btn-sm">筛选</button>
        </div>
      </div>
      <div id="memListWrap"></div>
    </section>
  `;

  const loadList = async () => {
    const qs = new URLSearchParams({
      q: filters.q,
      kind: filters.kind,
      status: filters.status,
      pin: filters.pin ? '1' : '',
    });
    const data = await apiGet(`/api/memories?${qs.toString()}`);
    container.querySelector('#memStatsBadge').textContent = `总计 ${data.total} 条 · 钉住 ${data.pinned_count}/${data.pin_max} · 作废 ${data.retired_count}`;
    const hn = data.handnote || {};
    container.querySelector('#hnDate').textContent = hn.date ? `${hn.date} ${hn.ts || ''}` : '暂无手记';
    container.querySelector('#hnMost').value = hn.most || '';
    container.querySelector('#hnFelt').value = hn.felt || '';
    container.querySelector('#hnTomorrow').value = hn.tomorrow || '';

    const wrap = container.querySelector('#memListWrap');
    if (!data.items.length) {
      wrap.innerHTML = '<div style="padding:28px;text-align:center;color:var(--muted);">暂无匹配的长期记忆</div>';
      return;
    }

    wrap.innerHTML = data.items.map((it) => `
      <div class="memory-item ${it.superseded_by ? 'retired' : ''}">
        <div class="memory-head">
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <span class="badge badge-primary">${esc(KIND_LABELS[it.kind] || it.kind)}</span>
            ${it.pin ? '<span class="badge badge-pin">已钉住</span>' : ''}
            ${it.superseded_by ? `<span class="badge badge-retired">${esc(it.superseded_by)}</span>` : ''}
            ${it.tags ? `<span class="badge">#${esc(it.tags)}</span>` : ''}
          </div>
          <div style="display:flex;gap:6px;">
            ${!it.superseded_by ? `<button class="btn btn-sm btn-ghost act-pin" data-idx="${it.index}" data-pin="${it.pin ? '0' : '1'}">${it.pin ? '取消钉住' : '钉住'}</button>` : ''}
            ${it.superseded_by
              ? `<button class="btn btn-sm btn-ghost act-restore" data-idx="${it.index}">撤销作废</button>`
              : `<button class="btn btn-sm btn-ghost act-retire" data-idx="${it.index}">作废冲销</button>`}
          </div>
        </div>
        <p class="memory-text">${esc(it.text)}</p>
        <div class="memory-meta">
          <span class="mono">${esc(it.ts || '未记时间')}</span>
          <span>来源：${esc(it.who || '未知')} · ${esc(it.src || '未记录')}</span>
          <span class="mono">翻看 ${it.refs || 0} 次</span>
        </div>
      </div>
    `).join('');

    wrap.querySelectorAll('.act-pin').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await apiPost(`/api/memories/${btn.dataset.idx}/pin`, { pin: btn.dataset.pin === '1' });
          toast(btn.dataset.pin === '1' ? '已钉住该记忆' : '已取消钉住', 'ok');
          await loadList();
        } catch (err) { toast(err.message, 'danger'); }
      });
    });

    wrap.querySelectorAll('.act-retire').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const ok = await confirmModal('标记作废（冲销）', '该记忆会被标记为作废，不再作为依据注入上下文，但会保留在历史账本中可撤销。', '确认作废', true);
        if (!ok) return;
        try {
          await apiPost(`/api/memories/${btn.dataset.idx}/retire`, { reason: '控制台作废' });
          toast('已标记作废冲销', 'ok');
          await loadList();
        } catch (err) { toast(err.message, 'danger'); }
      });
    });

    wrap.querySelectorAll('.act-restore').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await apiPost(`/api/memories/${btn.dataset.idx}/restore`, {});
          toast('已恢复该记忆为有效状态', 'ok');
          await loadList();
        } catch (err) { toast(err.message, 'danger'); }
      });
    });
  };

  container.querySelector('#btnCopyDshMem').addEventListener('click', async () => {
    const ok = await copyText(DSH_BATCH_IMPORT_PROMPT);
    toast(ok ? '已复制 DSH 批量导入指令，粘贴给 DSH 并替换你的旧文件路径即可' : '复制失败，请从《使用说明书.md》手动复制', ok ? 'ok' : 'warn');
  });

  container.querySelector('#btnInject').addEventListener('click', async () => {
    try {
      await apiPost('/api/memories', {
        text: container.querySelector('#injText').value,
        kind: container.querySelector('#injKind').value,
        tags: container.querySelector('#injTags').value,
        who: container.querySelector('#injWho').value,
        pin: container.querySelector('#injPin').checked,
      });
      container.querySelector('#injText').value = '';
      container.querySelector('#injTags').value = '';
      toast('新记忆已写入账本', 'ok');
      await loadList();
    } catch (err) { toast(err.message, 'danger'); }
  });

  container.querySelector('#btnSaveHandnote').addEventListener('click', async () => {
    try {
      await apiPost('/api/handnote', {
        most: container.querySelector('#hnMost').value,
        felt: container.querySelector('#hnFelt').value,
        tomorrow: container.querySelector('#hnTomorrow').value,
      });
      toast('每日手记已更新', 'ok');
      await loadList();
    } catch (err) { toast(err.message, 'danger'); }
  });

  const syncFilters = () => {
    filters.q = container.querySelector('#fMemQ').value.trim();
    filters.kind = container.querySelector('#fMemKind').value;
    filters.status = container.querySelector('#fMemStatus').value;
    filters.pin = container.querySelector('#fMemPin').checked;
    loadList();
  };
  container.querySelector('#btnMemSearch').addEventListener('click', syncFilters);
  container.querySelector('#fMemQ').addEventListener('keydown', (e) => { if (e.key === 'Enter') syncFilters(); });

  await loadList();
}

async function renderDayMemory(container) {
  const data = await apiGet('/api/day-memory?limit=200');
  const rowsHtml = data.items.map((r) => `
    <tr>
      <td class="mono">${esc(r.time_str)}</td>
      <td><span class="badge">${esc(r.scope)}</span></td>
      <td><span class="badge badge-primary">${esc(r.kind)}</span></td>
      <td>${esc(r.actor || '-')}</td>
      <td>${esc(r.text)}</td>
      <td class="mono">${r.ttl_hours}h</td>
    </tr>
  `).join('') || '<tr><td colspan="6" style="text-align:center;color:var(--muted);">当前 48 小时滑动窗口内暂无事件记录</td></tr>';

  container.innerHTML = `
    <section class="card">
      <div class="card-title">
        <span>48 小时当日记忆流水</span>
        <span class="mono badge">有效条数 ${data.total} · 分区 ${data.scopes.length} 个</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>时间</th><th>受众分区</th><th>类别</th><th>角色</th><th>内容</th><th>剩余 TTL</th></tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </section>
  `;
}

async function renderStarsea(container) {
  container.innerHTML = `
    <section class="card">
      <div class="card-title">
        <span>识海三维星图（只读投影）</span>
        <div style="display:flex;gap:8px;align-items:center;">
          <span class="mono badge" id="seaInfo">就绪</span>
          <button id="btnRebuildSea" class="btn btn-primary btn-sm">重新投影识海</button>
          <a class="btn btn-sm btn-ghost" href="/api/starsea/html" target="_blank" rel="noopener">新窗口全屏打开</a>
        </div>
      </div>
      <iframe id="starseaFrame" class="embed-frame" src="/api/starsea/html" title="识海星图"></iframe>
    </section>
  `;

  container.querySelector('#btnRebuildSea').addEventListener('click', async () => {
    try {
      const res = await apiPost('/api/starsea/build', {});
      container.querySelector('#seaInfo').textContent = `${res.nodes} 颗星 · ${res.links} 条连线`;
      container.querySelector('#starseaFrame').src = `/api/starsea/html?t=${Date.now()}`;
      toast(`识海星图已重建（${res.nodes} 颗星）`, 'ok');
    } catch (err) {
      toast(err.message, 'danger');
    }
  });
}

async function renderBackups(container) {
  const { backups } = await apiGet('/api/backups');
  const rows = backups.map((b) => `
    <tr>
      <td class="mono">${esc(b.filename)}</td>
      <td class="mono">${(b.size_bytes / 1024).toFixed(1)} KB</td>
      <td class="mono">${esc(b.modified_at)}</td>
      <td style="display:flex;gap:6px;">
        <a class="btn btn-sm btn-ghost" href="/api/backups/${encodeURIComponent(b.filename)}">下载</a>
        <button class="btn btn-sm btn-danger act-restore-file" data-fn="${esc(b.filename)}">恢复此档</button>
      </td>
    </tr>
  `).join('') || '<tr><td colspan="4" style="text-align:center;color:var(--muted);">暂无本地备份存档</td></tr>';

  container.innerHTML = `
    <div class="grid grid-2" style="margin-bottom:16px;">
      <section class="card">
        <div class="card-title"><span>一键打包完整存档</span></div>
        <p class="card-sub">完整备份配置、人格、三层记忆、48h 短记、表情包、房间私有状态及 ./home/ 全部创作目录。</p>
        <button id="btnCreateBackup" class="btn btn-primary">立即创建 .zip 备份</button>
      </section>

      <section class="card">
        <div class="card-title"><span>上传 .zip 恢复存档</span></div>
        <p class="card-sub">内置严格 Zip-Slip 越权路径拦截与恢复前自动保底快照。</p>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          <input id="inRestoreZip" type="file" accept=".zip" />
          <button id="btnUploadRestore" class="btn btn-danger btn-sm">校验并恢复</button>
        </div>
      </section>
    </div>

    <section class="card">
      <div class="card-title"><span>本地备份历史（runtime/backups/）</span></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>文件名</th><th>大小</th><th>创建时间</th><th>操作</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </section>
  `;

  container.querySelector('#btnCreateBackup').addEventListener('click', async () => {
    try {
      const res = await apiPost('/api/backups', {});
      toast(`已生成备份 ${res.filename}（含 ${res.file_count} 个文件）`, 'ok');
      await renderBackups(container);
    } catch (err) { toast(err.message, 'danger'); }
  });

  container.querySelector('#btnUploadRestore').addEventListener('click', async () => {
    const file = container.querySelector('#inRestoreZip').files[0];
    if (!file) { toast('请先选择 .zip 备份文件', 'warn'); return; }
    const ok = await confirmModal('确认恢复存档', `将从 ${file.name} 恢复配置、记忆与家庭目录。\n系统会先自动生成一份 pre-restore 保底备份。`, '开始恢复', true);
    if (!ok) return;
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await apiUpload('/api/backups/restore', fd);
      toast(`已安全恢复 ${res.restored_files} 个文件（保底档：${res.safety_backup}）`, 'ok');
      await renderBackups(container);
    } catch (err) { toast(err.message, 'danger'); }
  });

  container.querySelectorAll('.act-restore-file').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const fn = btn.dataset.fn;
      const ok = await confirmModal('确认恢复本地备份', `确定恢复 ${fn} 吗？恢复前会自动创建保底快照。`, '确认恢复', true);
      if (!ok) return;
      try {
        const res = await apiPost('/api/backups/restore', { filename: fn });
        toast(`已恢复 ${res.restored_files} 个文件`, 'ok');
        await renderBackups(container);
      } catch (err) { toast(err.message, 'danger'); }
    });
  });
}
