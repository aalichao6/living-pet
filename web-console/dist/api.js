let sessionToken = '';

export async function ensureSession() {
  if (sessionToken) return sessionToken;
  const res = await fetch('/api/session', { cache: 'no-store' });
  const data = await res.json();
  if (!data.ok) throw new Error(data.error || '无法建立本地会话');
  sessionToken = data.token;
  return sessionToken;
}

export async function apiGet(path) {
  const res = await fetch(path, { cache: 'no-store' });
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `请求失败 (${res.status})`);
  }
  return data;
}

export async function apiPost(path, body = {}) {
  const token = await ensureSession();
  const res = await fetch(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Console-Token': token,
    },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `提交失败 (${res.status})`);
  }
  return data;
}

export async function apiUpload(path, formData) {
  const token = await ensureSession();
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'X-Console-Token': token },
    body: formData,
  });
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `上传失败 (${res.status})`);
  }
  return data;
}

export function esc(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function toast(message, kind = 'info') {
  const stack = document.getElementById('toastStack');
  if (!stack) return;
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 3800);
}

export const DSH_BATCH_IMPORT_PROMPT = `请帮我把一批旧文件/聊天记录安全地批量迁移进我的 living-pet 数字家人仓库，严格按以下步骤执行：

【我的路径】
1. living-pet 仓库路径：<请替换成你的 living-pet 文件夹路径，例如 ./living-pet>
2. 我的旧文件/聊天记录路径：<请替换成你的旧文件或文件夹路径，支持 txt/md/json 等>

【硬性要求】
1. 先完整阅读 living-pet 仓库内的 \`docs/MEMORY_SPEC.md\`（记忆存储与批量注入规范），100% 遵守里面的字段定义、字数限制、Pin 数量建议与 \`audience\` 可见性隔离铁律，不要靠猜。
2. 写入任何文件前，先自动备份现有的 \`config/persona.md\`、\`runtime/astrbot/data/memory/memories.jsonl\` 以及 \`./home/\` 相关目标文件到 \`runtime/backups/\`。
3. 严禁把几万字未拆分原文直接塞进人格或单条记忆！请把我的旧材料去重提炼并合理分流为 4 类：
   ① 人格设定补充：精炼整合进 \`config/persona.md\`（总长度控制在 800~2000 字，保持稳定以保护前缀缓存）；
   ② 钉住（Pin）的核心永久记忆：挑选最核心的身份、关系、底线和长期偏好，以 \`"pin": true\` 写入 \`runtime/astrbot/data/memory/memories.jsonl\`（建议控制在 8~12 条，绝不超过硬上限 17 条，留出空位给她以后自己钉）；
   ③ 带正确 \`audience\` 标签的条状长期记忆：拆成每条 ≤200 字的原子记忆（标清真实日期 \`ts\`、\`kind\`、\`tags\` 与 \`audience\`，私人内容一律标 \`"owner"\` 或 \`"self"\`，严禁私密内容标 \`"public"\`）；
   ④ 长文原件归档：把需要完整留底的旧日记按日期放进 \`./home/diary/\`，长篇设定集与完整旧对话归档放进 \`./home/drawer/\`，供她日后按需翻阅。
4. 写入完成后，自动运行脚本逐行校验 JSONL 合法性、字段长度、Pin 总数、总条数上限（≤600）与目录沙箱边界，确认零错误后向我汇报：新增/更新了哪些文件、钉住了哪几条、共注入多少条记忆。`;

export async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      // Fallback below
    }
  }
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  const ok = document.execCommand('copy');
  ta.remove();
  return ok;
}

export function confirmModal(title, body, confirmText = '确认', danger = false) {
  return new Promise((resolve) => {
    const backdrop = document.getElementById('modalBackdrop');
    const tEl = document.getElementById('modalTitle');
    const bEl = document.getElementById('modalBody');
    const btnOk = document.getElementById('modalConfirm');
    const btnCancel = document.getElementById('modalCancel');

    tEl.textContent = title;
    bEl.textContent = body;
    btnOk.textContent = confirmText;
    btnOk.className = `btn ${danger ? 'btn-danger' : 'btn-primary'}`;
    backdrop.hidden = false;

    const cleanup = (val) => {
      backdrop.hidden = true;
      btnOk.onclick = null;
      btnCancel.onclick = null;
      resolve(val);
    };
    btnOk.onclick = () => cleanup(true);
    btnCancel.onclick = () => cleanup(false);
  });
}
