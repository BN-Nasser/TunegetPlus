import { app, BrowserWindow, clipboard, ipcMain, shell } from 'electron';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startSidecar, stopSidecar } from './sidecar.js';
const currentDirectory = path.dirname(fileURLToPath(import.meta.url));
let sidecar;
let mainWindow;
let clipboardWatcherEnabled = false;
let lastClipboard = '';
let clipboardTimer;
function isSupportedMediaUrl(value) {
    return /^https?:\/\/\S+$/i.test(value) && /(youtube|youtu\.be|vimeo|soundcloud|twitch|dailymotion)/i.test(value);
}
function setClipboardWatcher(enabled) {
    clipboardWatcherEnabled = enabled;
    if (!enabled) {
        if (clipboardTimer)
            clearInterval(clipboardTimer);
        clipboardTimer = undefined;
        return;
    }
    if (clipboardTimer)
        return;
    clipboardTimer = setInterval(() => {
        if (!clipboardWatcherEnabled)
            return;
        const value = clipboard.readText().trim();
        if (value && value !== lastClipboard && isSupportedMediaUrl(value)) {
            lastClipboard = value;
            mainWindow?.webContents.send('clipboard:media-url', value);
        }
    }, 1500);
}
async function createWindow() {
    sidecar = await startSidecar().catch(() => undefined);
    mainWindow = new BrowserWindow({ width: 1280, height: 820, minWidth: 900, minHeight: 620, backgroundColor: '#101312', title: 'VidFlow', webPreferences: { preload: path.join(currentDirectory, '../preload/preload.js'), contextIsolation: true, nodeIntegration: false, sandbox: true } });
    if (process.env.VITE_DEV_SERVER_URL)
        await mainWindow.loadURL(process.env.VITE_DEV_SERVER_URL);
    else
        await mainWindow.loadFile(path.join(currentDirectory, '../renderer/index.html'));
}
ipcMain.handle('sidecar:request', async (_event, endpoint) => {
    if (!sidecar)
        throw new Error('Sidecar is offline');
    const response = await fetch(`http://127.0.0.1:${sidecar.port}${endpoint}`, { headers: { 'X-VidFlow-Token': sidecar.token } });
    if (!response.ok)
        throw new Error(`Sidecar request failed (${response.status})`);
    return response.json();
});
ipcMain.handle('sidecar:analyze', async (_event, url) => {
    if (!sidecar)
        throw new Error('Sidecar is offline');
    const response = await fetch(`http://127.0.0.1:${sidecar.port}/api/v1/analyze`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-VidFlow-Token': sidecar.token }, body: JSON.stringify({ url }) });
    if (!response.ok)
        throw new Error((await response.json()).detail ?? `Sidecar request failed (${response.status})`);
    return response.json();
});
ipcMain.handle('sidecar:start-download', async (_event, download) => {
    if (!sidecar)
        throw new Error('Sidecar is offline');
    const response = await fetch(`http://127.0.0.1:${sidecar.port}/api/v1/downloads`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-VidFlow-Token': sidecar.token }, body: JSON.stringify(download) });
    if (!response.ok)
        throw new Error((await response.json()).detail ?? `Sidecar request failed (${response.status})`);
    return response.json();
});
ipcMain.handle('sidecar:cancel-download', async (_event, jobId) => {
    if (!sidecar)
        throw new Error('Sidecar is offline');
    const response = await fetch(`http://127.0.0.1:${sidecar.port}/api/v1/downloads/${jobId}/cancel`, { method: 'POST', headers: { 'X-VidFlow-Token': sidecar.token } });
    if (!response.ok)
        throw new Error(`Sidecar request failed (${response.status})`);
    return response.json();
});
ipcMain.handle('sidecar:retry-download', async (_event, jobId) => {
    if (!sidecar)
        throw new Error('Sidecar is offline');
    const response = await fetch(`http://127.0.0.1:${sidecar.port}/api/v1/downloads/${jobId}/retry`, { method: 'POST', headers: { 'X-VidFlow-Token': sidecar.token } });
    if (!response.ok)
        throw new Error((await response.json()).detail ?? `Sidecar request failed (${response.status})`);
    return response.json();
});
ipcMain.handle('sidecar:websocket-url', () => {
    if (!sidecar)
        throw new Error('Sidecar is offline');
    return `ws://127.0.0.1:${sidecar.port}/ws?token=${encodeURIComponent(sidecar.token)}`;
});
ipcMain.handle('clipboard-watcher:set-enabled', (_event, enabled) => {
    setClipboardWatcher(enabled);
    return clipboardWatcherEnabled;
});
ipcMain.handle('shell:open-external', async (_event, url) => {
    if (!/^https:\/\//i.test(url))
        throw new Error('Only HTTPS links can be opened externally');
    await shell.openExternal(url);
});
app.whenReady().then(createWindow);
app.on('window-all-closed', () => { setClipboardWatcher(false); stopSidecar(); if (process.platform !== 'darwin')
    app.quit(); });
app.on('before-quit', stopSidecar);
