export interface ToolStatus { present: boolean; version: string | null; }
export interface HealthResponse { status: 'ok'; version: string; tools: { ffmpeg: ToolStatus; ffprobe: ToolStatus; 'yt-dlp': ToolStatus }; }
export interface CapabilitiesResponse { providers: string[]; downloads: boolean; history: boolean; }
export interface FormatOption { id: string; height: number | null; fps: number | null; vcodec: string; acodec: string; filesize: number | null; filesize_approx: number | null; label: string; }
export interface AnalyzeResponse { id: string; title: string; url: string; is_playlist: boolean; entries: Record<string, unknown>[]; formats: FormatOption[]; chapters: Record<string, unknown>[]; subtitles: string[]; automatic_captions: string[]; }
export interface DownloadEvent { job_id: string; status: string; downloaded_bytes?: number; total_bytes?: number; speed?: number | null; eta?: number | null; error?: string; }
export interface QueueRecord { url: string; title: string; status: string; created_at: string; }
export interface HistoryRecord { url: string; title: string; file_path: string; completed_at: string; }
export interface DownloadRequest { url: string; format_id: string; output_dir?: string; mode?: 'video' | 'audio'; chapters_enabled?: boolean; subtitles_enabled?: boolean; subtitles_langs?: string[]; chapter_ranges?: [number, number][]; }
export interface SidecarStatus { state: 'connecting' | 'ready' | 'offline'; health?: HealthResponse; error?: string; }
export interface SidecarBridge { getHealth(): Promise<HealthResponse>; getCapabilities(): Promise<CapabilitiesResponse>; analyze(url: string): Promise<AnalyzeResponse>; startDownload(request: DownloadRequest): Promise<{ job_id: string; status: string }>; cancelDownload(jobId: string): Promise<{ job_id: string; status: string }>; retryDownload(jobId: string): Promise<{ job_id: string; status: string }>; getWebSocketUrl(): Promise<string>; openExternal(url: string): Promise<void>; retry(): Promise<SidecarStatus>; setClipboardWatcher(enabled: boolean): Promise<boolean>; onClipboardMediaUrl(listener: (url: string) => void): () => void; }
declare global { interface Window { vidflow?: SidecarBridge; } }