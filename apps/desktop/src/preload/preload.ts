import { contextBridge, ipcRenderer } from 'electron';
import type { AnalyzeResponse, CapabilitiesResponse, DownloadRequest, HealthResponse, HistoryRecord, QueueRecord, SidecarStatus } from '../shared/contracts.js';

const request = <T>(endpoint: string) => ipcRenderer.invoke('sidecar:request', endpoint) as Promise<T>;
contextBridge.exposeInMainWorld('vidflow', {
  getHealth: () => request<HealthResponse>('/api/v1/health'),
  getCapabilities: () => request<CapabilitiesResponse>('/api/v1/capabilities'),
  getQueue: () => request<QueueRecord[]>('/api/v1/queue'),
  getHistory: () => request<HistoryRecord[]>('/api/v1/history'),
  analyze: (url: string) => ipcRenderer.invoke('sidecar:analyze', url) as Promise<AnalyzeResponse>,
  startDownload: (download: DownloadRequest) => ipcRenderer.invoke('sidecar:start-download', download),
  cancelDownload: (jobId: string) => ipcRenderer.invoke('sidecar:cancel-download', jobId),
  retryDownload: (jobId: string) => ipcRenderer.invoke('sidecar:retry-download', jobId),
  getWebSocketUrl: () => ipcRenderer.invoke('sidecar:websocket-url') as Promise<string>,
  openExternal: (url: string) => ipcRenderer.invoke('shell:open-external', url) as Promise<void>,
  retry: async (): Promise<SidecarStatus> => { try { return { state: 'ready', health: await request<HealthResponse>('/api/v1/health') }; } catch (error) { return { state: 'offline', error: error instanceof Error ? error.message : 'Sidecar unavailable' }; } },
  setClipboardWatcher: (enabled: boolean) => ipcRenderer.invoke('clipboard-watcher:set-enabled', enabled),
  onClipboardMediaUrl: (listener: (url: string) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, url: string) => listener(url);
    ipcRenderer.on('clipboard:media-url', handler);
    return () => ipcRenderer.removeListener('clipboard:media-url', handler);
  },
});