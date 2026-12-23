import { contextBridge, ipcRenderer } from 'electron';
const request = (endpoint) => ipcRenderer.invoke('sidecar:request', endpoint);
contextBridge.exposeInMainWorld('vidflow', {
    getHealth: () => request('/api/v1/health'),
    getCapabilities: () => request('/api/v1/capabilities'),
    getQueue: () => request('/api/v1/queue'),
    getHistory: () => request('/api/v1/history'),
    analyze: (url) => ipcRenderer.invoke('sidecar:analyze', url),
    startDownload: (download) => ipcRenderer.invoke('sidecar:start-download', download),
    cancelDownload: (jobId) => ipcRenderer.invoke('sidecar:cancel-download', jobId),
    retryDownload: (jobId) => ipcRenderer.invoke('sidecar:retry-download', jobId),
    getWebSocketUrl: () => ipcRenderer.invoke('sidecar:websocket-url'),
    openExternal: (url) => ipcRenderer.invoke('shell:open-external', url),
    retry: async () => { try {
        return { state: 'ready', health: await request('/api/v1/health') };
    }
    catch (error) {
        return { state: 'offline', error: error instanceof Error ? error.message : 'Sidecar unavailable' };
    } },
    setClipboardWatcher: (enabled) => ipcRenderer.invoke('clipboard-watcher:set-enabled', enabled),
    onClipboardMediaUrl: (listener) => {
        const handler = (_event, url) => listener(url);
        ipcRenderer.on('clipboard:media-url', handler);
        return () => ipcRenderer.removeListener('clipboard:media-url', handler);
    },
});
