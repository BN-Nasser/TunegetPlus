import { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Activity, ArrowDownToLine, Clock3, FolderOpen, History, Inbox, LayoutDashboard, Link2, Moon, Play, Plus, Settings2, Sun, TriangleAlert, X } from 'lucide-react';
import type { AnalyzeResponse, DownloadEvent, DownloadRequest, HealthResponse, HistoryRecord, SidecarStatus } from '../shared/contracts';
import { developer } from '../config/developer';

const nav = [{ label: 'Workspace', icon: LayoutDashboard }, { label: 'Queue', icon: Clock3 }, { label: 'History', icon: History }];

function getSidecarStatus(): Promise<SidecarStatus> {
  if (window.vidflow) return window.vidflow.retry();
  return fetch('http://127.0.0.1:8765/api/v1/health')
    .then(async (response) => {
      if (!response.ok) throw new Error(`Sidecar request failed (${response.status})`);
      return { state: 'ready' as const, health: await response.json() as HealthResponse };
    })
    .catch((error: unknown) => ({ state: 'offline' as const, error: error instanceof Error ? error.message : 'Sidecar unavailable' }));
}

async function analyzeUrl(url: string): Promise<AnalyzeResponse> {
  if (window.vidflow) return window.vidflow.analyze(url);
  const response = await fetch('http://127.0.0.1:8765/api/v1/analyze', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }) });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail ?? `Analyze failed (${response.status})`);
  return payload as AnalyzeResponse;
}

async function startDownload(request: DownloadRequest): Promise<{ job_id: string; status: string }> {
  if (window.vidflow) return window.vidflow.startDownload(request);
  const response = await fetch('http://127.0.0.1:8765/api/v1/downloads', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(request) });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail ?? `Download failed (${response.status})`);
  return payload;
}

async function cancelDownload(jobId: string): Promise<void> {
  if (window.vidflow) { await window.vidflow.cancelDownload(jobId); return; }
  await fetch(`http://127.0.0.1:8765/api/v1/downloads/${jobId}/cancel`, { method: 'POST' });
}

export function App() {
  const [status, setStatus] = useState<SidecarStatus>({ state: 'connecting' });
  const [dark, setDark] = useState(true);
  const [mediaUrl, setMediaUrl] = useState('');
  const [queue, setQueue] = useState<string[]>([]);
  const [queueError, setQueueError] = useState('');
  const [analysis, setAnalysis] = useState<AnalyzeResponse | undefined>();
  const [selectedFormat, setSelectedFormat] = useState('');
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [downloadEvent, setDownloadEvent] = useState<DownloadEvent | undefined>();
  const [chaptersEnabled, setChaptersEnabled] = useState(false);
  const [subtitlesEnabled, setSubtitlesEnabled] = useState(false);
  const [subtitleLanguage, setSubtitleLanguage] = useState('');
  const [clipboardWatcher, setClipboardWatcher] = useState(false);
  const [clipboardUrl, setClipboardUrl] = useState<string | undefined>();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [activeView, setActiveView] = useState<'workspace' | 'queue' | 'history'>('workspace');
  const [history, setHistory] = useState<HistoryRecord[]>([]);
  const [rtl, setRtl] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  useEffect(() => {
    getSidecarStatus().then(setStatus);
    fetch('http://127.0.0.1:8765/api/v1/queue').then((response) => response.ok ? response.json() : []).then((items: { url: string }[]) => setQueue(items.map((item) => item.url))).catch(() => undefined);
    fetch('http://127.0.0.1:8765/api/v1/history').then((response) => response.ok ? response.json() : []).then(setHistory).catch(() => undefined);
    return window.vidflow?.onClipboardMediaUrl(setClipboardUrl);
  }, []);
  useEffect(() => { void window.vidflow?.setClipboardWatcher(clipboardWatcher); }, [clipboardWatcher]);
  useEffect(() => {
    if (!settingsOpen) return;
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === 'Escape') setSettingsOpen(false); };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [settingsOpen]);
  function addToQueue(): void {
    const value = mediaUrl.trim();
    try {
      const parsed = new URL(value);
      if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error();
    } catch {
      setQueueError('Enter a valid http:// or https:// link.');
      return;
    }
    setQueue((current) => current.includes(value) ? current : [...current, value]);
    setMediaUrl('');
    setQueueError('');
  }
  async function analyze(): Promise<void> {
    const value = mediaUrl.trim();
    if (!value) return;
    setAnalysisLoading(true);
    setQueueError('');
    try {
      const result = await analyzeUrl(value);
      setAnalysis(result);
      setSelectedFormat(result.formats[0]?.id ?? 'bestvideo+bestaudio/best');
    } catch (error) {
      setQueueError(error instanceof Error ? error.message : 'Could not analyze this URL.');
    } finally { setAnalysisLoading(false); }
  }
  async function download(): Promise<void> {
    if (!analysis) return;
    try {
      const result = await startDownload({ url: analysis.url, format_id: selectedFormat || 'bestvideo+bestaudio/best', mode: 'video', chapters_enabled: chaptersEnabled && analysis.chapters.length > 0, subtitles_enabled: subtitlesEnabled, subtitles_langs: subtitleLanguage ? [subtitleLanguage] : [] });
      setDownloadEvent({ job_id: result.job_id, status: result.status });
      setQueue((current) => current.includes(analysis.url) ? current : [...current, analysis.url]);
    } catch (error) { setQueueError(error instanceof Error ? error.message : 'Could not start download.'); }
  }
  useEffect(() => {
    let socket: WebSocket | undefined;
    let active = true;
    const connect = async () => {
      try {
        const url = window.vidflow ? await window.vidflow.getWebSocketUrl() : 'ws://127.0.0.1:8765/ws';
        if (!active) return;
        socket = new WebSocket(url);
        socket.onmessage = (event) => {
          const downloadEvent = JSON.parse(event.data) as DownloadEvent;
          setDownloadEvent(downloadEvent);
          if (downloadEvent.status === 'verified') {
            fetch('http://127.0.0.1:8765/api/v1/history').then((response) => response.ok ? response.json() : []).then(setHistory).catch(() => undefined);
          }
        };
      } catch { /* REST status remains usable when WebSocket is unavailable. */ }
    };
    void connect();
    return () => { active = false; socket?.close(); };
  }, []);
  const health = status.health;
  const openExternal = (url: string) => window.vidflow?.openExternal?.(url) ?? window.open(url, '_blank', 'noopener,noreferrer');
  return <div className={dark ? 'app dark' : 'app'} dir={rtl ? 'rtl' : 'ltr'}>
    <aside className="sidebar"><div className="brand"><div className="brand-mark"><Activity size={18} /></div><span>vidflow</span><span className="beta">PHASE 07A</span></div><div className="nav-label">Library</div><nav>{nav.map(({ label, icon: Icon }) => <button className={activeView === label.toLowerCase() ? 'nav-item active' : 'nav-item'} key={label} onClick={() => setActiveView(label.toLowerCase() as 'workspace' | 'queue' | 'history')}><Icon size={17} /><span>{rtl ? (label === 'Workspace' ? 'مساحة العمل' : label === 'Queue' ? 'قائمة الانتظار' : 'السجل') : label}</span></button>)}</nav><div className="sidebar-bottom"><div className="side-note"><div className="pulse" /><div><strong>{rtl ? 'مساحة محلية' : 'Local workspace'}</strong><span>{rtl ? 'لا شيء يغادر جهازك' : 'Nothing leaves your device'}</span></div></div><button className="nav-item" onClick={() => setSettingsOpen(true)} aria-haspopup="dialog" aria-expanded={settingsOpen}><Settings2 size={17} /><span>{rtl ? 'الإعدادات' : 'Settings'}</span></button><label className="watch-toggle"><input type="checkbox" checked={clipboardWatcher} onChange={(event) => setClipboardWatcher(event.target.checked)} /><span>{rtl ? 'مراقبة الحافظة' : 'Watch clipboard'}</span></label></div></aside>
    <main className="main"><header className="topbar"><div><p className="eyebrow">{activeView === 'history' ? 'Library / History' : activeView === 'queue' ? 'Activity / Queue' : 'Workspace / Overview'}</p><h1>{activeView === 'history' ? 'Download history.' : activeView === 'queue' ? 'Your queue.' : 'Ready when you are.'}</h1></div><div className="top-actions"><button className="icon-button" aria-label="Toggle theme" onClick={() => setDark(!dark)}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button><div className="avatar">ML</div></div></header>
      {activeView === 'history' && <section className="panel library-panel"><div className="panel-heading"><div><span className="section-kicker">Library</span><h3>Completed downloads</h3></div><span className="count">{history.length} items</span></div>{history.length === 0 ? <div className="empty-state"><Inbox size={22} /><strong>No downloads yet</strong><p>Completed files will appear here after a download.</p></div> : <div className="history-list">{history.map((item) => <div className="history-item" key={item.url}><Link2 size={17} /><div><strong>{item.title}</strong><span>{item.file_path}</span></div></div>)}</div>}</section>}
      {activeView === 'queue' && <section className="panel library-panel"><div className="panel-heading"><div><span className="section-kicker">Activity</span><h3>Queued media</h3></div><span className="count">{queue.length} items</span></div><div className="queue-list">{queue.length === 0 ? <div className="empty-state"><Inbox size={22} /><strong>Queue is clear</strong></div> : queue.map((url) => <div className="queue-item" key={url}><Link2 size={17} /><span>{url}</span></div>)}</div></section>}
      {activeView === 'workspace' && <><section className="hero"><div className="hero-copy"><div className="status-line"><span className={status.state === 'ready' ? 'status-dot' : 'status-dot amber'} />{status.state === 'ready' ? 'Sidecar connected' : status.state === 'connecting' ? 'Connecting to local sidecar' : 'Sidecar offline'}</div><h2>Bring your media<br /><em>into focus.</em></h2><p>Paste a link to begin building your local media library. Provider support is being prepared for a future release.</p></div><div className="hero-orbit"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="orbit-core"><ArrowDownToLine size={25} /></div></div></section>
      <section className="composer"><div className="section-heading"><div><span className="section-kicker">New capture</span><h3>Analyze a media link</h3></div><span className="phase-tag">yt-dlp analysis</span></div><div className="input-row"><div className="link-field"><Link2 size={18} /><input aria-label="Media URL" value={mediaUrl} onChange={(event) => { setMediaUrl(event.target.value); setQueueError(''); setAnalysis(undefined); }} onKeyDown={(event) => { if (event.key === 'Enter') void analyze(); }} placeholder="Paste a YouTube, Vimeo, or other media URL" /></div><button className="primary-button" onClick={() => void analyze()} disabled={!mediaUrl.trim() || analysisLoading}><Play size={17} />{analysisLoading ? 'Analyzing...' : 'Analyze'}</button></div>{queueError && <p className="queue-error" role="alert">{queueError}</p>}{analysis && <div className="analysis-result"><strong>{analysis.title}</strong>{analysis.is_playlist ? <span>Playlist detected · {analysis.entries.length} flat entries</span> : <><label>Quality<select value={selectedFormat} onChange={(event) => setSelectedFormat(event.target.value)}>{analysis.formats.map((format) => <option key={format.id} value={format.id}>{format.label}</option>)}</select></label><div className="media-options"><label className={analysis.chapters.length ? '' : 'option-disabled'}><input type="checkbox" checked={chaptersEnabled} disabled={!analysis.chapters.length} onChange={(event) => setChaptersEnabled(event.target.checked)} /> Embed chapters {analysis.chapters.length ? `(${analysis.chapters.length})` : '(none found)'}</label><label><input type="checkbox" checked={subtitlesEnabled} onChange={(event) => setSubtitlesEnabled(event.target.checked)} /> Download subtitles</label>{subtitlesEnabled && <select aria-label="Subtitle language" value={subtitleLanguage} onChange={(event) => setSubtitleLanguage(event.target.value)}><option value="">Choose language</option>{[...analysis.subtitles, ...analysis.automatic_captions].map((language) => <option key={language} value={language}>{language}</option>)}</select>}</div><button className="primary-button" onClick={() => void download()} disabled={downloadEvent?.status === 'downloading'}><ArrowDownToLine size={17} />Download selected quality</button>{downloadEvent && <DownloadStatus event={downloadEvent} onCancel={() => void cancelDownload(downloadEvent.job_id)} />}</>}</div>}<div className="composer-footer"><span><TriangleAlert size={14} /> Downloads use yt-dlp and save to `~/Downloads/VidFlow`</span><span>Enter to analyze</span></div></section>
      <div className="grid"><section className="panel"><div className="panel-heading"><div><span className="section-kicker">Activity</span><h3>Queue</h3></div><span className="count">{queue.length} {queue.length === 1 ? 'item' : 'items'}</span></div>{queue.length === 0 ? <div className="empty-state"><div className="empty-icon"><Inbox size={22} /></div><strong>Your queue is clear</strong><p>Added media will appear here with progress and controls.</p></div> : <div className="queue-list">{queue.map((url) => <div className="queue-item" key={url}><div className="empty-icon"><Link2 size={17} /></div><span title={url}>{url}</span><button className="icon-button" aria-label={`Remove ${url}`} onClick={() => setQueue((current) => current.filter((item) => item !== url))}><X size={15} /></button></div>)}</div>}</section><section className="panel status-panel"><div className="panel-heading"><div><span className="section-kicker">Diagnostics</span><h3>System health</h3></div><button className="refresh" onClick={() => getSidecarStatus().then(setStatus)} aria-label="Refresh system health"><Activity size={16} /></button></div><ToolRow name="ffmpeg" health={health} /><ToolRow name="ffprobe" health={health} /><ToolRow name="yt-dlp" health={health} /><div className="panel-foot">Loopback only · Session protected</div></section></div></>}
    </main><AnimatePresence>{settingsOpen && <motion.div className="modal-backdrop" role="presentation" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={(event) => { if (event.target === event.currentTarget) setSettingsOpen(false); }}><motion.section className="settings-modal" role="dialog" aria-modal="true" aria-labelledby="settings-title" initial={{ opacity: 0, y: 12, scale: .98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 12, scale: .98 }}><div className="settings-header"><div><span className="section-kicker">Workspace</span><h2 id="settings-title">Settings</h2></div><button className="icon-button" aria-label="Close settings" onClick={() => setSettingsOpen(false)}><X size={17} /></button></div><div className="settings-row"><div><strong>Appearance</strong><span>Choose the workspace theme.</span></div><button className="settings-choice" onClick={() => setDark(!dark)}>{dark ? 'Dark' : 'Light'}</button></div><div className="settings-row"><div><strong>Clipboard watcher</strong><span>Suggest supported media links from your clipboard.</span></div><input type="checkbox" checked={clipboardWatcher} onChange={(event) => setClipboardWatcher(event.target.checked)} /></div><div className="settings-footer"><span>VidFlow runs locally on this device.</span><button className="primary-button" onClick={() => setSettingsOpen(false)}>Done</button></div></motion.section></motion.div>}{clipboardUrl && <motion.div className="toast" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 12 }}><Link2 size={16} /><span>Download this link?</span><button onClick={() => setClipboardUrl(undefined)}>Review</button><button aria-label="Dismiss clipboard link" onClick={() => setClipboardUrl(undefined)}><X size={16} /></button></motion.div>}{status.state === 'offline' && <motion.div className="toast" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 12 }}><X size={16} /><span>{status.error ?? 'Sidecar unavailable'}</span><button onClick={() => getSidecarStatus().then(setStatus)}>Retry</button></motion.div>}</AnimatePresence>
  </div>;
}

function ToolRow({ name, health }: { name: string; health?: HealthResponse }) { const tool = health?.tools[name as keyof HealthResponse['tools']]; return <div className="tool-row"><div className="tool-icon"><Activity size={15} /></div><div><strong>{name}</strong><span>{tool?.version ?? (health ? 'Not detected' : 'Checking availability...')}</span></div><span className={tool?.present ? 'tool-state ready' : health ? 'tool-state missing' : 'tool-state checking'}>{tool?.present ? 'Ready' : health ? 'Missing' : 'Checking'}</span></div>; }

function DownloadStatus({ event, onCancel }: { event: DownloadEvent; onCancel: () => void }) {
  const progress = event.total_bytes ? Math.min(100, Math.round(((event.downloaded_bytes ?? 0) / event.total_bytes) * 100)) : undefined;
  return <div className="download-status"><span>{event.status === 'finished' ? 'Download complete' : event.status === 'error' ? event.error ?? 'Download failed' : `Download ${event.status}`}</span>{progress !== undefined && <><progress value={progress} max="100" /><b>{progress}%</b></>}{['queued', 'started', 'downloading'].includes(event.status) && <button className="settings-choice" onClick={onCancel}>Cancel download</button>}</div>;
}