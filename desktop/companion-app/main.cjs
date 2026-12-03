const { app, BrowserWindow, dialog, Menu, shell } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const roomURL = 'http://127.0.0.1:13110/room/';
const consoleURL = 'http://127.0.0.1:13120/';
const roomOrigin = new URL(roomURL).origin;
const profile = path.join(__dirname, 'profile');
const smoke = process.argv.includes('--room-smoke');
const data = smoke ? path.join(profile, 'smoke') : profile;
const paths = {
  appData: data,
  userData: path.join(data, 'settings'),
  sessionData: path.join(data, 'session'),
  logs: path.join(data, 'logs'),
  crashDumps: path.join(data, 'crashes'),
  temp: path.join(data, 'temp'),
};
for (const [name, location] of Object.entries(paths)) {
  fs.mkdirSync(location, { recursive: true });
  app.setPath(name, location);
}
process.env.TEMP = paths.temp;
process.env.TMP = paths.temp;
app.commandLine.appendSwitch('disk-cache-dir', path.join(data, 'cache'));
app.commandLine.appendSwitch('disable-background-networking');
app.setAppUserModelId('Yueyue.Room');

let window;
async function openRoom() {
  window = new BrowserWindow({
    title: 'living-pet Room',
    width: 1460,
    height: 900,
    minWidth: 760,
    minHeight: 520,
    show: false,
    icon: path.join(__dirname, 'home.ico'),
    backgroundColor: '#10282f',
    webPreferences: { nodeIntegration: false, contextIsolation: true, sandbox: true },
  });
  window.on('closed', () => { window = null; });
  const contents = window.webContents;
  const guard = (event, url) => {
    if (new URL(url).origin !== roomOrigin) event.preventDefault();
  };
  contents.on('will-navigate', guard);
  contents.on('will-redirect', guard);
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  contents.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  contents.session.setPermissionCheckHandler(() => false);
  contents.session.on('will-download', event => event.preventDefault());
  contents.on('context-menu', () => {
    const ctxMenu = Menu.buildFromTemplate([
      { label: '打开管理控制台 (127.0.0.1:13120)', click: () => shell.openExternal(consoleURL) },
      { type: 'separator' },
      { label: '刷新房间画面', click: () => window && !window.isDestroyed() && window.reload() },
    ]);
    ctxMenu.popup({ window });
  });
  contents.on('before-input-event', (event, input) => {
    if (input.type === 'keyDown' && input.control && input.shift && input.key.toLowerCase() === 'm') {
      event.preventDefault();
      shell.openExternal(consoleURL);
    }
  });
  try {
    await window.loadURL(roomURL);
    if (smoke) {
      const result = await contents.executeJavaScript(`(${sceneCheck.toString()})()`);
      fs.writeFileSync(path.join(data, 'result.json'), JSON.stringify(result));
      app.exit(result.loaded && result.webgl && result.title.includes('living-pet Room') ? 0 : 1);
    } else {
      window.show();
    }
  } catch (error) {
    if (smoke) {
      fs.writeFileSync(path.join(data, 'result.json'), JSON.stringify({ error: error.message }));
      app.exit(1);
    } else {
      const choice = dialog.showMessageBoxSync({
        type: 'warning',
        title: 'living-pet Room',
        message: '暂时连不上living-pet Room',
        detail: '请确认 AstrBot 已启动，然后重试。',
        buttons: ['重试', '退出'],
        cancelId: 1,
      });
      if (choice === 0 && window && !window.isDestroyed()) {
        await retryRoom();
      } else app.quit();
    }
  }
}

async function retryRoom() {
  try {
    await window.loadURL(roomURL);
    window.show();
  } catch {
    dialog.showErrorBox('living-pet Room', '房间服务暂未启动。AstrBot 启动后可以重新打开living-pet Room。');
    app.quit();
  }
}

function sceneCheck() {
  return new Promise(resolve => {
    const deadline = Date.now() + 20000;
    const timer = setInterval(() => {
      const loaded = document.querySelector('#loading')?.classList.contains('hide') === true;
      const errors = window.__homeErrors || [];
      if (loaded || errors.length || Date.now() >= deadline) {
        clearInterval(timer);
        const canvas = document.querySelector('#scene');
        const webgl = Boolean(canvas?.getContext('webgl2'));
        resolve({ loaded, webgl, title: document.title, errors, electron: /Electron\//.test(navigator.userAgent) });
      }
    }, 200);
  });
}

if (!smoke && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!window) return;
    if (window.isMinimized()) window.restore();
    if (window.isVisible()) window.focus();
  });
  app.whenReady().then(() => {
    Menu.setApplicationMenu(null);
    return openRoom();
  });
  app.on('window-all-closed', () => app.quit());
}
