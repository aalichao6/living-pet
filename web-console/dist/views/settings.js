import { apiGet, apiPost, copyText, DSH_BATCH_IMPORT_PROMPT, esc, toast } from '../api.js';

const SECRET_MASK = '__UNCHANGED__';

function splitList(text) {
  return String(text || '').split(/[,，\n]/).map((s) => s.trim()).filter(Boolean);
}

function parseKVMap(text) {
  const out = {};
  for (const line of String(text || '').split('\n')) {
    const t = line.trim();
    if (!t || !t.includes('=')) continue;
    const [k, ...rest] = t.split('=');
    const key = k.trim();
    const val = rest.join('=').trim();
    if (key) out[key] = val;
  }
  return out;
}

function fmtKVMap(obj) {
  return Object.entries(obj || {}).map(([k, v]) => `${k}=${v}`).join('\n');
}

export async function renderSettings(root, ctx) {
  const [{ settings: s, secrets_present: sec }, bili] = await Promise.all([
    apiGet('/api/settings'),
    apiGet('/api/bili/status').catch(() => ({ has_sessdata: false, has_csrf: false, has_buvid3: false, uid: '', binding: {} })),
  ]);
  const id = s.identity || {};
  const svc = s.services || {};
  const paint = s.paint || {};
  const bb = bili.binding || {};

  root.innerHTML = `
    <div class="page-head">
      <div>
        <h1>全局配置与 API 密钥</h1>
        <p>所有配置统一写入 gitignored 的 <code class="mono">config/settings.json</code>，密钥读取时自动脱敏保护。</p>
      </div>
      <button id="btnSaveAllSettings" class="btn btn-primary">保存全部配置</button>
    </div>

    <div class="grid grid-2">
      <section class="card">
        <div class="card-title"><span>角色身份与社交白名单</span></div>
        <div class="grid grid-2">
          <div class="field"><label>角色名称 (bot_name)</label><input id="idBotName" type="text" value="${esc(id.bot_name)}" /></div>
          <div class="field"><label>昵称 (bot_nickname)</label><input id="idBotNick" type="text" value="${esc(id.bot_nickname)}" /></div>
          <div class="field"><label>角色 QQ 号 (bot_qq)</label><input id="idBotQQ" type="text" class="mono" value="${esc(id.bot_qq)}" /></div>
          <div class="field"><label>人设 ID (persona_id)</label><input id="idPersona" type="text" class="mono" value="${esc(id.persona_id)}" /></div>
          <div class="field"><label>主人称呼 (owner_name)</label><input id="idOwnerName" type="text" value="${esc(id.owner_name)}" /></div>
          <div class="field"><label>主人 QQ 号 (owner_qq)</label><input id="idOwnerQQ" type="text" class="mono" value="${esc(id.owner_qq)}" /></div>
        </div>
        <div class="field">
          <label>唤醒词（逗号分隔）</label>
          <input id="idWakes" type="text" value="${esc((id.wake_names || []).join(', '))}" />
        </div>
        <div class="field">
          <label>信任私聊用户 QQ（逗号分隔，自动包含主人）</label>
          <input id="idTrusted" type="text" class="mono" value="${esc((id.trusted_private_users || []).join(', '))}" />
        </div>
        <div class="field">
          <label>允许活动的群聊（每行 <code>群号=群名</code>）</label>
          <textarea id="idGroups" class="mono" style="min-height:76px;">${esc(fmtKVMap(id.allowed_groups))}</textarea>
        </div>
        <div class="grid grid-2">
          <div class="field"><label>仅 @ 回复群号（逗号分隔）</label><input id="idAtOnly" type="text" class="mono" value="${esc((id.at_only_groups || []).join(', '))}" /></div>
          <div class="field"><label>B 站主人 UID / 自身 UID</label><input id="idBiliOwner" type="text" class="mono" placeholder="主人 UID" value="${esc(id.bili_owner_uid)}" /></div>
        </div>
      </section>

      <section class="card">
        <div class="card-title"><span>本地服务与协议端连接</span></div>
        <div class="field">
          <label>OneBot v11 HTTP 地址（如 SnowLuma / NapCatQQ / Lagrange.Core）</label>
          <input id="svcOneBot" type="text" class="mono" value="${esc(svc.onebot_http_url)}" />
          <span class="hint">仓库作者目前实际在用的是 SnowLuma；本框架通过标准 OneBot v11 协议解耦，兼容 SnowLuma / NapCatQQ / Lagrange.Core 等任意协议端（需单独部署）。</span>
        </div>
        <div class="grid grid-2">
          <div class="field"><label>AstrBot Dashboard URL</label><input id="svcAbUrl" type="text" class="mono" value="${esc(svc.astrbot_dashboard_url)}" /></div>
          <div class="field"><label>AstrBot 用户名</label><input id="svcAbUser" type="text" class="mono" value="${esc(svc.astrbot_username)}" /></div>
        </div>
        <div class="field">
          <label>AstrBot Dashboard 密码（支持明文输入自动转 MD5） ${sec['services.astrbot_password_md5'] ? '<span class="badge badge-ok">已配置</span>' : '<span class="badge">未配置</span>'}</label>
          <input id="svcAbPwd" type="password" placeholder="${sec['services.astrbot_password_md5'] ? '留空保持原密码不变' : '填写用于单插件热重载'}" />
        </div>
        <div class="grid grid-2">
          <div class="field"><label>房间服务端口 (room_port)</label><input id="svcRoomPort" type="number" class="mono" value="${esc(svc.room_port)}" /></div>
          <div class="field"><label>控制台端口 (console_port)</label><input id="svcConsolePort" type="number" class="mono" value="${esc(svc.console_port)}" /></div>
        </div>
        <div class="field">
          <label>启用瞬态视图（Transient View）的缓存友好域名（逗号分隔）</label>
          <input id="svcTransient" type="text" class="mono" value="${esc((svc.transient_view_hosts || []).join(', '))}" />
        </div>
      </section>
    </div>

    <section class="card" style="margin-top:16px;">
      <div class="card-title"><span>水彩画画与看图模型密钥（yueyue_paint）</span></div>
      <p class="card-sub">支持 ModelScope 魔搭 / 智谱 CogView-Flash / 硅基流动多后端自动降级；填写任意一个免费密钥即可画画。</p>
      <div class="grid grid-3">
        <div class="field">
          <label>ModelScope Token ${sec['paint.modelscope_token'] ? '<span class="badge badge-ok">已保存</span>' : ''}</label>
          <input id="pMsToken" type="password" placeholder="${sec['paint.modelscope_token'] ? '留空保持不变' : '输入魔搭 API Token'}" />
        </div>
        <div class="field">
          <label>智谱 API Key ${sec['paint.zhipu_api_key'] ? '<span class="badge badge-ok">已保存</span>' : ''}</label>
          <input id="pZpKey" type="password" placeholder="${sec['paint.zhipu_api_key'] ? '留空保持不变' : '输入智谱 API Key'}" />
        </div>
        <div class="field">
          <label>硅基流动 API Key ${sec['paint.siliconflow_api_key'] ? '<span class="badge badge-ok">已保存</span>' : ''}</label>
          <input id="pSfKey" type="password" placeholder="${sec['paint.siliconflow_api_key'] ? '留空保持不变' : '输入 SiliconFlow Key'}" />
        </div>
      </div>
      <div class="grid grid-3">
        <div class="field"><label>ModelScope 绘图模型</label><input id="pMsImg" type="text" class="mono" value="${esc(paint.modelscope_image_model)}" /></div>
        <div class="field"><label>ModelScope 视觉理解模型</label><input id="pMsVlm" type="text" class="mono" value="${esc(paint.modelscope_vlm_model)}" /></div>
        <div class="field"><label>智谱绘图模型</label><input id="pZpImg" type="text" class="mono" value="${esc(paint.zhipu_image_model)}" /></div>
      </div>
      <div class="field">
        <label>默认画风底座提示词 (style_base)</label>
        <input id="pStyleBase" type="text" value="${esc(paint.style_base)}" />
      </div>
    </section>

    <section class="card" style="margin-top:16px;">
      <div class="card-title">
        <span>B 站账号登录与互动绑定（plugins/bili）</span>
        <span id="biliStatusBadge" class="badge ${bili.has_sessdata ? 'badge-ok' : ''}">
          ${bili.has_sessdata ? `已保存本机登录态${bili.uid ? ` (UID: ${esc(bili.uid)})` : ''}` : '未登录（仅公开热榜）'}
        </span>
      </div>
      <p class="card-sub">凭据仅保存在本机忽略目录 <code class="mono">runtime/astrbot/data/bili/cookie.json</code>，绝不上传 Git 或回显明文。登录后可使用 B 站搜索、读字幕、首页挑片、实播与收件箱互动。</p>

      <div class="grid grid-2">
        <div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
            <button id="btnBiliQr" class="btn btn-primary btn-sm" type="button">生成 B 站扫码登录二维码</button>
            <button id="btnBiliVerify" class="btn btn-sm" type="button">联网验证当前登录态</button>
            <button id="btnBiliLogout" class="btn btn-ghost btn-sm" type="button" ${bili.has_cookie_file ? '' : 'disabled'}>退出并清除 Cookie</button>
          </div>
          <div id="biliQrWrap" hidden style="padding:12px;border:1px solid var(--border);border-radius:var(--radius-sm);background:var(--bg);text-align:center;">
            <img id="biliQrImg" alt="B 站登录二维码" style="width:184px;height:184px;background:#fff;padding:6px;border-radius:8px;" />
            <div id="biliQrStatus" style="margin-top:8px;font-size:13px;color:var(--text-2);">请打开手机 B 站 App 扫一扫</div>
          </div>
          <div id="biliVerifyMsg" style="margin-top:8px;font-size:12.5px;color:var(--muted);">
            状态项：SESSDATA ${bili.has_sessdata ? '✓' : '✗'} · bili_jct ${bili.has_csrf ? '✓' : '✗'} · buvid3 ${bili.has_buvid3 ? '✓' : '✗'}
          </div>
        </div>

        <div>
          <div class="field">
            <label>备选：直接粘贴浏览器 B 站 Cookie 字符串</label>
            <textarea id="inBiliCookie" class="mono" style="min-height:74px;font-size:12px;" placeholder="例如：SESSDATA=xxx; bili_jct=xxx; DedeUserID=123456; buvid3=xxx"></textarea>
            <span class="hint">在浏览器登录 bilibili.com → 按 F12 → 网络(Network) 任选请求复制 Request Header 里的 Cookie 即可。</span>
          </div>
          <button id="btnSaveBiliCookie" class="btn btn-sm" type="button">解析并保存 Cookie</button>
        </div>
      </div>

      <hr style="border:0;border-top:1px solid var(--border);margin:16px 0;" />
      <div class="grid grid-4">
        <div class="field" style="margin:0;">
          <label>角色 B 站 UID（发件号）</label>
          <input id="biliSenderUid" type="text" class="mono" placeholder="扫码后自动填充" value="${esc(bb.sender_uid || bili.uid || id.bili_self_uid || '')}" />
        </div>
        <div class="field" style="margin:0;">
          <label>主人 B 站 UID（收件/@ 目标）</label>
          <input id="biliReceiverUid" type="text" class="mono" placeholder="主人的 B 站纯数字 UID" value="${esc(bb.receiver_uid || id.bili_owner_uid || '')}" />
        </div>
        <div class="field" style="margin:0;">
          <label>私信主人通道 (dm)</label>
          <select id="biliDmMode">
            <option value="enabled" ${(bb.dm || 'enabled') === 'enabled' ? 'selected' : ''}>开启 (enabled)</option>
            <option value="verify" ${bb.dm === 'verify' ? 'selected' : ''}>仅核验 (verify)</option>
            <option value="off" ${bb.dm === 'off' ? 'selected' : ''}>关闭 (off)</option>
          </select>
        </div>
        <div class="field" style="margin:0;">
          <label>评论区 @ 主人 (mention)</label>
          <select id="biliMentionMode">
            <option value="enabled" ${(bb.mention || 'enabled') === 'enabled' ? 'selected' : ''}>开启 (enabled)</option>
            <option value="verify" ${bb.mention === 'verify' ? 'selected' : ''}>仅核验 (verify)</option>
            <option value="off" ${bb.mention === 'off' ? 'selected' : ''}>关闭 (off)</option>
          </select>
        </div>
      </div>
      <div style="margin-top:10px;display:flex;align-items:center;gap:10px;">
        <button id="btnSaveBiliBinding" class="btn btn-sm" type="button">生成/保存 B 站互动绑定 (owner-contact.json)</button>
        <span class="badge ${bb.configured ? 'badge-ok' : ''}">${bb.configured ? 'owner-contact.json 已就绪' : '尚未绑定双方 UID'}</span>
      </div>
    </section>
  `;

  let qrPollTimer = null;
  const stopQrPoll = () => {
    if (qrPollTimer) { clearInterval(qrPollTimer); qrPollTimer = null; }
  };

  root.querySelector('#btnBiliQr').addEventListener('click', async () => {
    stopQrPoll();
    const wrap = root.querySelector('#biliQrWrap');
    const img = root.querySelector('#biliQrImg');
    const st = root.querySelector('#biliQrStatus');
    try {
      const res = await apiPost('/api/bili/qr/generate', {});
      wrap.hidden = false;
      if (res.qr_image) {
        img.hidden = false;
        img.src = res.qr_image;
      } else {
        img.hidden = true;
      }
      st.textContent = '请打开手机 B 站 App 扫一扫确认登录…';
      const key = res.qrcode_key;
      qrPollTimer = setInterval(async () => {
        if (!root.querySelector('#biliQrStatus')) { stopQrPoll(); return; }
        try {
          const p = await apiGet(`/api/bili/qr/poll?key=${encodeURIComponent(key)}`);
          st.textContent = p.message || p.state;
          if (p.state === 'confirmed') {
            stopQrPoll();
            toast('B 站扫码登录成功！Cookie 已安全保存到本机', 'ok');
            await renderSettings(root, ctx);
          } else if (p.state === 'expired' || p.state === 'error') {
            stopQrPoll();
          }
        } catch (err) {
          stopQrPoll();
          st.textContent = `轮询中断：${err.message}`;
        }
      }, 2200);
    } catch (err) {
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnBiliVerify').addEventListener('click', async () => {
    const msgEl = root.querySelector('#biliVerifyMsg');
    msgEl.textContent = '正在向 B 站核验登录态…';
    try {
      const st = await apiGet('/api/bili/status?verify=1');
      if (st.online_verified) {
        toast(`B 站登录有效：${st.uname || '已登录'} (UID: ${st.uid})`, 'ok');
        msgEl.textContent = `联网验证通过：${st.uname || '已登录'} (UID: ${st.uid}) · SESSDATA ✓ · bili_jct ${st.has_csrf ? '✓' : '✗'} · buvid3 ${st.has_buvid3 ? '✓' : '✗'}`;
      } else {
        toast(st.verify_note || '当前未登录或 Cookie 已过期', 'warn');
        msgEl.textContent = st.verify_note || '当前未登录或 Cookie 已失效，请扫码或重新粘贴 Cookie';
      }
    } catch (err) {
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnBiliLogout').addEventListener('click', async () => {
    stopQrPoll();
    try {
      await apiPost('/api/bili/logout', {});
      toast('已清除本机 B 站登录 Cookie', 'ok');
      await renderSettings(root, ctx);
    } catch (err) {
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnSaveBiliCookie').addEventListener('click', async () => {
    const raw = root.querySelector('#inBiliCookie').value.trim();
    if (!raw) { toast('请先粘贴浏览器 Cookie 字符串', 'warn'); return; }
    try {
      const res = await apiPost('/api/bili/cookie', { raw_cookie: raw });
      toast(res.message || 'Cookie 已保存', 'ok');
      await renderSettings(root, ctx);
    } catch (err) {
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnSaveBiliBinding').addEventListener('click', async () => {
    try {
      await apiPost('/api/bili/binding', {
        sender_uid: root.querySelector('#biliSenderUid').value.trim(),
        receiver_uid: root.querySelector('#biliReceiverUid').value.trim(),
        dm: root.querySelector('#biliDmMode').value,
        mention: root.querySelector('#biliMentionMode').value,
      });
      toast('B 站双方 UID 绑定（owner-contact.json）已自动生成并保存', 'ok');
      await renderSettings(root, ctx);
    } catch (err) {
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnSaveAllSettings').addEventListener('click', async () => {
    const pwdInput = root.querySelector('#svcAbPwd').value.trim();
    const msInput = root.querySelector('#pMsToken').value.trim();
    const zpInput = root.querySelector('#pZpKey').value.trim();
    const sfInput = root.querySelector('#pSfKey').value.trim();

    const payload = {
      identity: {
        bot_name: root.querySelector('#idBotName').value.trim() || '小宠',
        bot_nickname: root.querySelector('#idBotNick').value.trim() || '小宠',
        bot_qq: root.querySelector('#idBotQQ').value.trim(),
        persona_id: root.querySelector('#idPersona').value.trim() || 'default',
        owner_name: root.querySelector('#idOwnerName').value.trim() || '主人',
        owner_qq: root.querySelector('#idOwnerQQ').value.trim(),
        wake_names: splitList(root.querySelector('#idWakes').value),
        trusted_private_users: splitList(root.querySelector('#idTrusted').value),
        allowed_groups: parseKVMap(root.querySelector('#idGroups').value),
        at_only_groups: splitList(root.querySelector('#idAtOnly').value),
        bili_owner_uid: root.querySelector('#idBiliOwner').value.trim(),
      },
      services: {
        onebot_http_url: root.querySelector('#svcOneBot').value.trim(),
        astrbot_dashboard_url: root.querySelector('#svcAbUrl').value.trim(),
        astrbot_username: root.querySelector('#svcAbUser').value.trim(),
        astrbot_password_md5: pwdInput || SECRET_MASK,
        room_port: parseInt(root.querySelector('#svcRoomPort').value || '13110', 10),
        console_port: parseInt(root.querySelector('#svcConsolePort').value || '13120', 10),
        transient_view_hosts: splitList(root.querySelector('#svcTransient').value),
      },
      paint: {
        modelscope_token: msInput || SECRET_MASK,
        zhipu_api_key: zpInput || SECRET_MASK,
        siliconflow_api_key: sfInput || SECRET_MASK,
        modelscope_image_model: root.querySelector('#pMsImg').value.trim(),
        modelscope_vlm_model: root.querySelector('#pMsVlm').value.trim(),
        zhipu_image_model: root.querySelector('#pZpImg').value.trim(),
        style_base: root.querySelector('#pStyleBase').value.trim(),
      },
    };

    try {
      await apiPost('/api/settings', payload);
      toast('全局配置已保存并自动热加载', 'ok');
      await ctx.refreshTopbar();
      await renderSettings(root, ctx);
    } catch (err) {
      toast(err.message, 'danger');
    }
  });
}

export async function renderPersonaStudio(root) {
  const data = await apiGet('/api/persona-manual');
  const p = data.persona;
  const m = data.manual;
  const warns = (m.sections || []).filter((x) => x.exceeds_limit);

  const secBadges = (m.sections || []).map((sec) => `
    <span class="badge ${sec.exceeds_limit ? 'badge-retired' : 'badge-ok'}" title="单节正文 ${sec.chars} / ${sec.limit} 字">
      ${esc(sec.title)} (${sec.chars}字)
    </span>
  `).join(' ');

  root.innerHTML = `
    <div class="page-head">
      <div>
        <h1>人格与工具手册工作台</h1>
        <p>人设保持精简稳定以最大化前缀缓存命中率；操作细节写在按需查阅的 <code class="mono">${esc(m.path)}</code>。</p>
      </div>
      <button id="btnCopyDshPersona" class="btn btn-sm" type="button" title="复制给 DSH 自动提炼旧设定与旧记忆">批量导入大量旧设定/旧记忆？一键复制 DSH 指令</button>
    </div>

    <div class="grid grid-2">
      <section class="card">
        <div class="card-title">
          <span>角色人格（${esc(p.path)}）</span>
          <span class="mono badge" id="personaCharBadge">${p.chars} 字</span>
        </div>
        <div class="field">
          <textarea id="taPersona" style="min-height:440px;">${esc(p.content)}</textarea>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <label style="display:inline-flex;align-items:center;gap:6px;font-size:13px;color:var(--text-2);">
            <input id="chkSyncDb" type="checkbox" ${p.db_available ? 'checked' : 'disabled'} />
            同步写入 AstrBot data_v4.db (persona_id=${esc(p.persona_id)})${p.db_available ? '' : '（未检测到数据库）'}
          </label>
          <button id="btnSavePersona" class="btn btn-primary btn-sm">保存人格</button>
        </div>
      </section>

      <section class="card">
        <div class="card-title">
          <span>按需工具手册（${esc(m.path)}）</span>
          <span class="mono badge">单节截断线 ${m.limit} 字</span>
        </div>
        ${warns.length
          ? `<div class="alert alert-warn">注意：以下章节超过 ${m.limit} 字，<code>read_manual</code> 查阅时尾部会被截断：${warns.map((w) => esc(w.title)).join('、')}</div>`
          : `<div class="alert alert-ok">全部 ${m.sections.length} 个章节均在 ${m.limit} 字安全窗口内。</div>`}
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;">${secBadges}</div>
        <div class="field">
          <textarea id="taManual" class="mono" style="min-height:370px;font-size:12.5px;">${esc(m.content)}</textarea>
        </div>
        <div style="display:flex;justify-content:flex-end;">
          <button id="btnSaveManual" class="btn btn-primary btn-sm">保存手册并校验字数</button>
        </div>
      </section>
    </div>
  `;

  root.querySelector('#btnCopyDshPersona').addEventListener('click', async () => {
    const ok = await copyText(DSH_BATCH_IMPORT_PROMPT);
    toast(ok ? '已复制 DSH 批量导入指令（自动遵循 docs/MEMORY_SPEC.md 规范）' : '复制失败，请从《使用说明书.md》手动复制', ok ? 'ok' : 'warn');
  });

  root.querySelector('#taPersona').addEventListener('input', (e) => {
    root.querySelector('#personaCharBadge').textContent = `${e.target.value.length} 字`;
  });

  root.querySelector('#btnSavePersona').addEventListener('click', async () => {
    try {
      const res = await apiPost('/api/persona', {
        content: root.querySelector('#taPersona').value,
        sync_db: root.querySelector('#chkSyncDb').checked,
      });
      toast(`人格已保存（${res.chars} 字）${res.db_note ? ' · ' + res.db_note : ''}`, 'ok');
    } catch (err) {
      toast(err.message, 'danger');
    }
  });

  root.querySelector('#btnSaveManual').addEventListener('click', async () => {
    try {
      const res = await apiPost('/api/manual', { content: root.querySelector('#taManual').value });
      if (res.warnings && res.warnings.length) {
        toast(`手册已保存，但 ${res.warnings.join('、')} 超过 1800 字截断线`, 'warn');
      } else {
        toast('手册已保存，所有章节长度均健康', 'ok');
      }
      await renderPersonaStudio(root);
    } catch (err) {
      toast(err.message, 'danger');
    }
  });
}
