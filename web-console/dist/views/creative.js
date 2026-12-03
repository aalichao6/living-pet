import { apiGet, apiPost, apiUpload, confirmModal, esc, toast } from '../api.js';

export async function renderRoomWardrobe(root) {
  const data = await apiGet('/api/wardrobe');
  const outfitsHtml = (data.outfits || []).map((o) => {
    const active = o.id === data.active_outfit;
    return `
      <div class="gallery-card">
        ${o.preview_url
          ? `<img class="gallery-thumb" src="${esc(o.preview_url)}" alt="${esc(o.label)}" />`
          : `<div class="gallery-thumb">${o.builtin ? '内置程序化造型' : '自定义服装'}</div>`}
        <div class="gallery-body">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <strong>${esc(o.label)}</strong>
            ${active ? '<span class="badge badge-ok">穿着中</span>' : ''}
          </div>
          <span>${esc(o.desc || o.id)}</span>
          <div style="margin-top:8px;">
            <button class="btn btn-sm ${active ? 'btn-ghost' : 'btn-primary'} act-wear" data-id="${esc(o.id)}" ${active ? 'disabled' : ''}>
              ${active ? '当前服装' : '换上这套'}
            </button>
          </div>
        </div>
      </div>
    `;
  }).join('');

  root.innerHTML = `
    <div class="page-head">
      <div>
        <h1>3D 房间与衣柜管理</h1>
        <p>查看房间状态、给角色换装，或上传你自己的 2D 服装三视图 / 3D <code class="mono">.glb</code> 形象模型。</p>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        <span class="badge ${data.room_online ? 'badge-ok' : ''}">${data.room_online ? '房间服务在线' : '房间服务未启动'}</span>
        <a class="btn btn-sm btn-primary" href="${esc(data.room_url)}" target="_blank" rel="noopener">新窗口进入房间</a>
      </div>
    </div>

    <div class="alert alert-info">${esc(data.assets_notice)}</div>

    <section class="card" style="margin-bottom:16px;">
      <div class="card-title">
        <span>衣柜服装（当前：${esc(data.active_outfit)}）</span>
        <button id="btnToggleRoomEmbed" class="btn btn-sm btn-ghost">${data.room_online ? '展开内嵌 3D 房间预览' : '房间离线（需先启动 AstrBot）'}</button>
      </div>
      <div id="roomEmbedWrap" hidden style="margin-bottom:16px;">
        <iframe class="embed-frame" style="height:520px;" src="${esc(data.room_url)}" title="3D 房间实时画面"></iframe>
      </div>
      <div class="gallery-grid">${outfitsHtml}</div>
    </section>

    <div class="grid grid-2">
      <section class="card">
        <div class="card-title"><span>上传新 2D 服装设定图</span></div>
        <p class="card-sub">保存至 <code class="mono">room/public/assets/outfits/&lt;id&gt;/</code>，用于扩展角色外观与参考换装。</p>
        <div class="grid grid-2">
          <div class="field"><label>服装 ID（英文/下划线）</label><input id="ofId" type="text" class="mono" placeholder="spring_dress" /></div>
          <div class="field"><label>服装名称</label><input id="ofLabel" type="text" placeholder="春日碎花裙" /></div>
        </div>
        <div class="field"><label>服装描述</label><input id="ofDesc" type="text" placeholder="浅绿色碎花连衣裙配草编发卡" /></div>
        <div class="grid grid-2">
          <div class="field"><label>正面立绘 (front.png)</label><input id="ofFront" type="file" accept="image/*" /></div>
          <div class="field"><label>预览图 (preview.png)</label><input id="ofPreview" type="file" accept="image/*" /></div>
          <div class="field"><label>侧面图 (side.png，可选)</label><input id="ofSide" type="file" accept="image/*" /></div>
          <div class="field"><label>背面图 (back.png，可选)</label><input id="ofBack" type="file" accept="image/*" /></div>
        </div>
        <button id="btnUploadOutfit" class="btn btn-primary btn-sm">上传并注册服装</button>
      </section>

      <section class="card">
        <div class="card-title">
          <span>自定义 3D 模型（.glb 槽位）</span>
          <span class="badge ${data.custom_glb_active ? 'badge-primary' : 'badge-ok'}">${data.custom_glb_active ? '已挂载自定义 GLB' : '默认程序化 ChibiActor 3D'}</span>
        </div>
        <p class="card-sub">开源仓库默认不随仓分发第三方 .glb 模型；你可在此上传自有合规 .glb 模型（脚底位于 y=0，正面朝 +Z），或一键切回零素材程序化 3D 形象。</p>
        <div class="field">
          <label>选择本地 .glb 模型文件（≤80MB）</label>
          <input id="inGlbFile" type="file" accept=".glb" />
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button id="btnUploadGlb" class="btn btn-primary btn-sm">上传并启用 GLB</button>
          <button id="btnResetGlb" class="btn btn-sm btn-ghost" ${data.custom_glb_active ? '' : 'disabled'}>恢复默认程序化 3D</button>
        </div>
        ${(data.glb_models || []).length ? `<p class="hint" style="margin-top:10px;">目录已有模型：${data.glb_models.map((g) => `${esc(g.filename)} (${g.size_mb}MB)`).join('、')}</p>` : ''}
      </section>
    </div>
  `;

  root.querySelector('#btnToggleRoomEmbed').addEventListener('click', (e) => {
    const wrap = root.querySelector('#roomEmbedWrap');
    wrap.hidden = !wrap.hidden;
    e.target.textContent = wrap.hidden ? '展开内嵌 3D 房间预览' : '收起内嵌 3D 房间预览';
  });

  root.querySelectorAll('.act-wear').forEach((btn) => {
    btn.addEventListener('click', async () => {
      try {
        await apiPost('/api/wardrobe/switch', { outfit_id: btn.dataset.id });
        toast(`已切换服装为 ${btn.dataset.id}`, 'ok');
        await renderRoomWardrobe(root);
      } catch (err) { toast(err.message, 'danger'); }
    });
  });

  root.querySelector('#btnUploadOutfit').addEventListener('click', async () => {
    const fd = new FormData();
    fd.append('outfit_id', root.querySelector('#ofId').value.trim());
    fd.append('label', root.querySelector('#ofLabel').value.trim());
    fd.append('desc', root.querySelector('#ofDesc').value.trim());
    const slots = [['front', '#ofFront'], ['preview', '#ofPreview'], ['side', '#ofSide'], ['back', '#ofBack']];
    for (const [k, sel] of slots) {
      const f = root.querySelector(sel).files[0];
      if (f) fd.append(k, f);
    }
    try {
      await apiUpload('/api/wardrobe/upload-outfit', fd);
      toast('新服装已上传并加入衣柜', 'ok');
      await renderRoomWardrobe(root);
    } catch (err) { toast(err.message, 'danger'); }
  });

  root.querySelector('#btnUploadGlb').addEventListener('click', async () => {
    const f = root.querySelector('#inGlbFile').files[0];
    if (!f) { toast('请先选择 .glb 文件', 'warn'); return; }
    const fd = new FormData();
    fd.append('file', f);
    fd.append('activate', 'true');
    try {
      const res = await apiUpload('/api/wardrobe/upload-glb', fd);
      toast(`已启用 3D 模型 ${res.filename} (${res.size_mb}MB)`, 'ok');
      await renderRoomWardrobe(root);
    } catch (err) { toast(err.message, 'danger'); }
  });

  root.querySelector('#btnResetGlb').addEventListener('click', async () => {
    const ok = await confirmModal('切回程序化 3D 形象', '将移除运行时激活的 da-feiyu.opt.glb，恢复默认零素材程序化 ChibiActor 3D。', '确认切回');
    if (!ok) return;
    try {
      await apiPost('/api/wardrobe/reset-glb', {});
      toast('已恢复默认程序化 3D 角色', 'ok');
      await renderRoomWardrobe(root);
    } catch (err) { toast(err.message, 'danger'); }
  });
}

export async function renderCreativeHub(root) {
  let activeTab = 'diary';

  root.innerHTML = `
    <div class="page-head">
      <div>
        <h1>日记、抽屉与创作空间（./home/ 沙箱）</h1>
        <p>翻看角色写的日记、信件与小抽屉，浏览水彩画册，拖拽上传画画参考素材与表情包。</p>
      </div>
    </div>
    <div class="tabs" id="creativeTabs">
      <button class="tab-btn active" data-tab="diary">日记本</button>
      <button class="tab-btn" data-tab="letters">信箱与手账</button>
      <button class="tab-btn" data-tab="drawer">小抽屉</button>
      <button class="tab-btn" data-tab="album">水彩画册</button>
      <button class="tab-btn" data-tab="materials">画画素材库</button>
      <button class="tab-btn" data-tab="stickers">表情包管家</button>
    </div>
    <div id="creativeBody"></div>
  `;

  const body = root.querySelector('#creativeBody');
  const openTab = async (tab) => {
    activeTab = tab;
    root.querySelectorAll('#creativeTabs .tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
    body.innerHTML = '<div class="loading-box">加载中…</div>';
    if (['diary', 'letters', 'drawer'].includes(tab)) {
      await renderSandboxEditor(body, tab);
    } else if (tab === 'album' || tab === 'materials') {
      await renderAlbumOrMaterials(body, tab);
    } else {
      await renderStickers(body);
    }
  };

  root.querySelectorAll('#creativeTabs .tab-btn').forEach((b) => {
    b.addEventListener('click', () => openTab(b.dataset.tab));
  });
  await openTab(activeTab);
}

async function renderSandboxEditor(container, area) {
  const { files } = await apiGet(`/api/home/${area}`);
  let currentPath = files[0]?.rel_path || '';

  container.innerHTML = `
    <div class="split-pane">
      <section class="card">
        <div class="card-title">
          <span>文件列表 (${files.length})</span>
          <button id="btnNewFile" class="btn btn-sm btn-ghost">新建</button>
        </div>
        <ul class="file-list" id="sbFileList">
          ${files.map((f) => `
            <li>
              <button data-path="${esc(f.rel_path)}" class="${f.rel_path === currentPath ? 'active' : ''}">
                <span>${esc(f.rel_path)}</span>
                <span class="mono" style="font-size:11px;color:var(--muted);">${esc(f.modified_at.slice(5))}</span>
              </button>
            </li>
          `).join('') || '<li style="padding:18px;color:var(--muted);font-size:13px;">目录为空</li>'}
        </ul>
      </section>

      <section class="card">
        <div class="card-title">
          <span class="mono" id="sbCurPath">${esc(currentPath || '未选择文件')}</span>
          <button id="btnSaveSb" class="btn btn-primary btn-sm">保存文件</button>
        </div>
        <div class="field">
          <input id="sbPathInput" type="text" class="mono" placeholder="相对路径，例如 2026-12-03.txt" value="${esc(currentPath)}" />
        </div>
        <div class="field">
          <textarea id="sbContent" style="min-height:390px;"></textarea>
        </div>
      </section>
    </div>
  `;

  const loadFile = async (rel) => {
    if (!rel) return;
    currentPath = rel;
    container.querySelector('#sbCurPath').textContent = rel;
    container.querySelector('#sbPathInput').value = rel;
    container.querySelectorAll('#sbFileList button').forEach((b) => b.classList.toggle('active', b.dataset.path === rel));
    try {
      const res = await apiGet(`/api/home/${area}/file?path=${encodeURIComponent(rel)}`);
      container.querySelector('#sbContent').value = res.content;
    } catch (err) { toast(err.message, 'danger'); }
  };

  container.querySelectorAll('#sbFileList button').forEach((btn) => {
    btn.addEventListener('click', () => loadFile(btn.dataset.path));
  });

  container.querySelector('#btnNewFile').addEventListener('click', () => {
    const today = new Date().toISOString().slice(0, 10);
    container.querySelector('#sbPathInput').value = area === 'diary' ? `${today}.txt` : `note-${today}.md`;
    container.querySelector('#sbCurPath').textContent = '新建草稿';
    container.querySelector('#sbContent').value = '';
    container.querySelector('#sbContent').focus();
  });

  container.querySelector('#btnSaveSb').addEventListener('click', async () => {
    const p = container.querySelector('#sbPathInput').value.trim();
    const content = container.querySelector('#sbContent').value;
    try {
      await apiPost(`/api/home/${area}/file`, { path: p, content });
      toast(`已安全写入 ./home/${area}/${p}`, 'ok');
      await renderSandboxEditor(container, area);
    } catch (err) { toast(err.message, 'danger'); }
  });

  if (currentPath) await loadFile(currentPath);
}

async function renderAlbumOrMaterials(container, mode) {
  const data = await apiGet('/api/album-materials');
  if (mode === 'album') {
    const cards = (data.album || []).map((a) => `
      <div class="gallery-card">
        ${a.image_url ? `<img class="gallery-thumb" src="${esc(a.image_url)}" alt="${esc(a.title || '画作')}" />` : '<div class="gallery-thumb">暂无图片文件</div>'}
        <div class="gallery-body">
          <strong>${esc(a.title || a.filename || '未命名水彩画')}</strong>
          <span>${esc(a.prompt || a.note || '')}</span>
          <span class="mono">${esc(a.ts || '')}</span>
        </div>
      </div>
    `).join('') || '<div style="padding:36px;text-align:center;color:var(--muted);">画册里还没有作品，配好画画密钥后可以让角色自由创作。</div>';

    container.innerHTML = `
      <section class="card">
        <div class="card-title"><span>水彩画册（./home/album/）</span><span class="badge mono">${(data.album || []).length} 幅</span></div>
        <div class="gallery-grid">${cards}</div>
      </section>
    `;
    return;
  }

  const cards = (data.materials || []).map((m) => `
    <div class="gallery-card">
      ${m.image_url ? `<img class="gallery-thumb" src="${esc(m.image_url)}" alt="${esc(m.title || '素材')}" />` : '<div class="gallery-thumb">素材文件</div>'}
      <div class="gallery-body">
        <strong>${esc(m.title || m.filename)}</strong>
        <span>${esc(m.note || m.vision_summary || '')}</span>
        <span class="mono">${esc(m.material_id || '')} · ${esc(m.audience || 'self')}</span>
      </div>
    </div>
  `).join('') || '<div style="padding:28px;text-align:center;color:var(--muted);">素材库暂无参考图，可拖拽上传角色设定/场景参考图。</div>';

  container.innerHTML = `
    <section class="card" style="margin-bottom:16px;">
      <div class="card-title"><span>往素材库添加参考图（./home/materials/）</span></div>
      <div class="grid grid-3">
        <div class="field"><label>素材标题</label><input id="matTitle" type="text" placeholder="例如：小黄花卫衣三视图" /></div>
        <div class="field"><label>备注 / 给角色看的说明</label><input id="matNote" type="text" placeholder="画画时参考这件衣服的配色与发卡" /></div>
        <div class="field">
          <label>可见受众</label>
          <select id="matAudience">
            <option value="self">self（仅私密/自主创作）</option>
            <option value="owner">owner（主人私聊可用）</option>
            <option value="public">public（公开群聊可用）</option>
          </select>
        </div>
      </div>
      <div id="matDropzone" class="dropzone">
        点击选择或将参考图片拖放到这里（PNG / JPG / WebP，≤15MB）
        <input id="matFileInput" type="file" accept="image/*" hidden />
        <div id="matFileLabel" class="mono" style="margin-top:6px;font-size:12px;"></div>
      </div>
      <div style="margin-top:12px;">
        <button id="btnUploadMat" class="btn btn-primary btn-sm">上传并索引到素材库</button>
      </div>
    </section>

    <section class="card">
      <div class="card-title"><span>已有参考素材</span><span class="badge mono">${(data.materials || []).length} 份</span></div>
      <div class="gallery-grid">${cards}</div>
    </section>
  `;

  let selectedFile = null;
  const dz = container.querySelector('#matDropzone');
  const fi = container.querySelector('#matFileInput');
  const fl = container.querySelector('#matFileLabel');
  const pick = (file) => { selectedFile = file; fl.textContent = file ? `已选择: ${file.name} (${(file.size / 1024).toFixed(1)} KB)` : ''; };
  dz.addEventListener('click', () => fi.click());
  fi.addEventListener('change', () => pick(fi.files[0]));
  dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('dragover'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('dragover'));
  dz.addEventListener('drop', (e) => { e.preventDefault(); dz.classList.remove('dragover'); if (e.dataTransfer.files[0]) pick(e.dataTransfer.files[0]); });

  container.querySelector('#btnUploadMat').addEventListener('click', async () => {
    if (!selectedFile) { toast('请先选择参考图片', 'warn'); return; }
    const fd = new FormData();
    fd.append('file', selectedFile);
    fd.append('title', container.querySelector('#matTitle').value.trim());
    fd.append('note', container.querySelector('#matNote').value.trim());
    fd.append('audience', container.querySelector('#matAudience').value);
    try {
      await apiUpload('/api/materials/upload', fd);
      toast('参考素材已加入素材库', 'ok');
      await renderAlbumOrMaterials(container, 'materials');
    } catch (err) { toast(err.message, 'danger'); }
  });
}

async function renderStickers(container) {
  const data = await apiGet('/api/stickers');
  const moodsHtml = (data.moods || []).map((m) => `
    <div style="margin-bottom:16px;">
      <h3 style="margin:0 0 8px;font-size:14px;">分类：<span class="badge badge-primary">${esc(m.mood)}</span> (${m.items.length})</h3>
      <div class="gallery-grid">
        ${m.items.map((it) => `
          <div class="gallery-card">
            ${it.image_url ? `<img class="gallery-thumb" src="${esc(it.image_url)}" alt="${esc(it.desc)}" />` : '<div class="gallery-thumb">表情包</div>'}
            <div class="gallery-body"><strong>${esc(it.filename)}</strong><span>${esc(it.desc || '无描述')}</span></div>
          </div>
        `).join('')}
      </div>
    </div>
  `).join('') || '<div style="padding:28px;text-align:center;color:var(--muted);">还没有添加表情包</div>';

  container.innerHTML = `
    <section class="card" style="margin-bottom:16px;">
      <div class="card-title"><span>添加表情包</span></div>
      <div class="grid grid-3">
        <div class="field"><label>情绪分类（如 happy / cute / hug）</label><input id="stkMood" type="text" value="cute" /></div>
        <div class="field"><label>画面与配字描述（发送后回传给角色）</label><input id="stkDesc" type="text" placeholder="写着“抱抱”的 Q 版小猫" /></div>
        <div class="field"><label>图片文件</label><input id="stkFile" type="file" accept="image/*" /></div>
      </div>
      <button id="btnUploadStk" class="btn btn-primary btn-sm">加入表情包库</button>
    </section>
    <section class="card">
      <div class="card-title"><span>表情包库</span><span class="badge mono">共 ${data.total} 张</span></div>
      ${moodsHtml}
    </section>
  `;

  container.querySelector('#btnUploadStk').addEventListener('click', async () => {
    const f = container.querySelector('#stkFile').files[0];
    if (!f) { toast('请选择表情包图片', 'warn'); return; }
    const fd = new FormData();
    fd.append('file', f);
    fd.append('mood', container.querySelector('#stkMood').value.trim());
    fd.append('desc', container.querySelector('#stkDesc').value.trim());
    try {
      await apiUpload('/api/stickers/upload', fd);
      toast('表情包已入库', 'ok');
      await renderStickers(container);
    } catch (err) { toast(err.message, 'danger'); }
  });
}
