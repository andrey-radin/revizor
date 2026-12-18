import axios from "axios";

export const api = axios.create({ baseURL: "/api/v1" });

/** Безопасное извлечение detail из axios-ошибки.
 *  FastAPI при 422 возвращает detail массивом объектов {loc,msg} —
 *  рендерить его напрямую в toast нельзя (React error #31). */
export function errDetail(e: unknown, fallback = "Ошибка"): string {
  const d = (e as any)?.response?.data?.detail;
  if (typeof d === "string" && d) return d;
  if (Array.isArray(d) && d.length) {
    return d.map((x: any) => (typeof x === "string" ? x : x?.msg || JSON.stringify(x))).join("; ");
  }
  return fallback;
}

// --- Сканирования -----------------------------------------------------------
export type RenderMode = "standard" | "fast" | "full";

export interface ScanStats {
  pages_analyzed?: number;
  pages_loaded?: number;
  pages_failed?: number;
  pages_skipped?: number;
  sitemap_timeout?: boolean;
  total_discovered?: number;
  limit_reached?: boolean;
  pages_processed?: number;
  total_violations?: number;
  chars_analyzed?: number;
  last_url?: string | null;
  rescan_hours?: number;
  error?: string;
}

export interface Scan {
  id: string;
  url: string;
  status: string;
  max_depth: number;
  max_pages: number;
  render_mode?: RenderMode | null;
  stats: ScanStats;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface PageInfo {
  id: string;
  url: string;
  depth: number;
  status: "ok" | "error" | "blocked" | "skipped";
  violations_count: number;
  text_length: number;
  skipped_reason?: string | null;
  fetch_engine?: string | null;
  http_status?: number | null;
  elapsed_ms?: number | null;
  links_count?: number | null;
}

export interface ScanDetail extends Scan {
  pages: PageInfo[];
}

export interface Violation {
  id: string;
  word: string;
  normal_form: string;
  violation_type: string;
  confidence: number;
  norm_ref?: string | null;
  context: string;
  page_url?: string | null;
  location?: string | null;
}

export interface ScanGroupedItem {
  word: string;
  normal_form: string;
  violation_type: string;
  confidence: number;
  norm_ref?: string | null;
  count: number;
  page_count: number;
  locations?: string[];
  repeated_pages?: number;
  repeated_blocks?: number;
  example_context: string;
  example_url?: string | null;
}

export interface ScanDiffItem {
  word: string;
  normal_form: string;
  violation_type: string;
  status: "new" | "fixed" | "common";
  count_current: number;
  count_baseline: number;
  norm_ref?: string | null;
}

export interface ScanDiff {
  current_id: string;
  baseline_id: string;
  new_count: number;
  fixed_count: number;
  common_count: number;
  items: ScanDiffItem[];
}

export async function startScan(url: string, max_pages = 50, max_depth = 2, rescan_hours?: number, render_mode: RenderMode = "standard") {
  const { data } = await api.post<Scan>("/scans", { url, max_pages, max_depth, rescan_hours, render_mode });
  return data;
}

export async function unscheduleScan(id: string) {
  const { data } = await api.post<{ status: string; updated: number }>(`/scans/${id}/unschedule`);
  return data;
}

export async function listScans() {
  const { data } = await api.get<Scan[]>("/scans");
  return data;
}

export async function getScan(id: string) {
  const { data } = await api.get<ScanDetail>(`/scans/${id}`);
  return data;
}

export async function pauseScan(id: string) {
  const { data } = await api.post(`/scans/${id}/pause`);
  return data;
}

export async function resumeScan(id: string) {
  const { data } = await api.post(`/scans/${id}/resume`);
  return data;
}

export async function stopScan(id: string) {
  const { data } = await api.post(`/scans/${id}/stop`);
  return data;
}

export async function deleteScan(id: string) {
  await api.delete(`/scans/${id}`);
}

export async function scanViolations(id: string) {
  const { data } = await api.get<Violation[]>(`/scans/${id}/violations`);
  return data;
}

export async function scanGrouped(id: string) {
  const { data } = await api.get<ScanGroupedItem[]>(`/scans/${id}/grouped`);
  return data;
}

export async function getScanDiff(id: string, against: string) {
  const { data } = await api.get<ScanDiff>(`/scans/${id}/diff`, { params: { against } });
  return data;
}

export function exportScanUrl(id: string, format: "xlsx" | "pdf") {
  return `/api/v1/scans/${id}/export?format=${format}`;
}

export function openScanStream(id: string, onEvent: (e: any) => void) {
  const es = new EventSource(`/api/v1/scans/${id}/stream`);
  es.onmessage = (ev) => {
    try { onEvent(JSON.parse(ev.data)); } catch { /* ignore */ }
  };
  es.onerror = () => es.close();
  return es;
}

// --- Проверка текста ---------------------------------------------------------
export interface TextFinding {
  word: string;
  normal_form: string;
  violation_type: string;
  confidence: number;
  norm_ref?: string | null;
  context: string;
  start: number;
  end: number;
}

export interface CheckTextResponse {
  findings: TextFinding[];
  total_tokens: number;
  findings_count: number;
  text: string;
  source_url?: string | null;
  note?: string | null;
}

export async function checkText(text: string, signal?: AbortSignal) {
  const { data } = await api.post<CheckTextResponse>("/check_text", { text }, { signal });
  return data;
}

export async function checkUrl(url: string, signal?: AbortSignal) {
  const { data } = await api.post<CheckTextResponse>("/check_url", { url }, { signal });
  return data;
}

export async function exportTextCheck(
  payload: {
    source: string;
    findings: TextFinding[];
    total_tokens: number;
    format: "xlsx" | "pdf";
  },
) {
  const { data } = await api.post("/check_export", payload, { responseType: "blob" });
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = `lingua-text-report.${payload.format}`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function uploadFile(file: File, signal?: AbortSignal) {
  const fd = new FormData();
  fd.append("file", file);
  const { data } = await api.post<CheckTextResponse>("/check_text/upload", fd, { signal });
  return data;
}

// --- Справочники -------------------------------------------------------------
export interface ExceptionEntry {
  id: string;
  word: string;
}

export interface Trademark {
  id: string;
  word: string;
  normal_form: string;
  note?: string | null;
}

export interface DictInfo {
  name: string;
  version: string;
  source: string;
  word_count: number;
}

export interface DictionariesResponse {
  dictionaries: DictInfo[];
  lexicon_total: number;
}

export interface TopFinding {
  word: string;
  normal_form: string;
  violation_type: string;
  count: number;
  scans: number;
}

export interface Stats {
  scans_total: number;
  scans_active: number;
  pages_total: number;
  violations_total: number;
  chars_analyzed: number;
  dictionaries_total: number;
  lexicon_total: number;
  top_findings: TopFinding[];
}

export async function getStats() {
  const { data } = await api.get<Stats>("/stats");
  return data;
}

export async function listExceptions() {
  const { data } = await api.get<ExceptionEntry[]>("/references/exceptions");
  return data;
}

export async function addException(word: string) {
  const { data } = await api.post<ExceptionEntry>("/references/exceptions", { word });
  return data;
}

export async function addExceptionsBulk(words: string[]) {
  const { data } = await api.post<{ added: number; skipped: number }>(
    "/references/exceptions/bulk", { words },
  );
  return data;
}

export async function deleteException(id: string) {
  await api.delete(`/references/exceptions/${id}`);
}

export async function listTrademarks() {
  const { data } = await api.get<Trademark[]>("/references/trademarks");
  return data;
}

export async function addTrademark(word: string, note?: string) {
  const { data } = await api.post<Trademark>("/references/trademarks", { word, note });
  return data;
}

export async function deleteTrademark(id: string) {
  await api.delete(`/references/trademarks/${id}`);
}

export async function listDictionaries() {
  const { data } = await api.get<DictionariesResponse>("/dictionaries");
  return data;
}

export async function reloadDictionaries() {
  const { data } = await api.post("/dictionaries/reload");
  return data;
}

// --- Аудиты сайта ------------------------------------------------------------
export interface AuditObservation {
  ok: boolean;
  requests: number;
  cookies: number;
  banner: { found: boolean; text: string; accept: boolean; reject: boolean };
  clicked?: string | null;
  error?: string | null;
  screenshot?: boolean;
}

export type AuditViewport = "desktop" | "mobile";

export interface AuditStats {
  observations?: Record<string, AuditObservation>;
  verdicts?: Record<string, number>;
  viewport?: AuditViewport;
  pages_checked?: number;
  pages_ok?: number;
  families?: Record<string, Record<string, number>>;
}

export interface AuditFinding {
  id: string;
  check_id: string;
  family: string;
  verdict: "violation" | "ok" | "needs_review" | "not_checked" | string;
  severity: string;
  title: string;
  subject: string;
  detail: string;
  norm_ref?: string | null;
  evidence: Record<string, unknown>;
}

export interface AuditRun {
  id: string;
  url: string;
  kind: string;
  status: string;
  stats: AuditStats;
  error?: string | null;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface AuditDetail extends AuditRun {
  findings: AuditFinding[];
}

export async function startAudit(url: string, viewport: AuditViewport = "desktop") {
  const { data } = await api.post<AuditRun>("/audits", { url, viewport });
  return data;
}

export async function listAudits() {
  const { data } = await api.get<AuditRun[]>("/audits");
  return data;
}

export async function getAudit(id: string) {
  const { data } = await api.get<AuditDetail>(`/audits/${id}`);
  return data;
}

export async function stopAudit(id: string) {
  const { data } = await api.post<{ status: string; current?: string }>(`/audits/${id}/stop`);
  return data;
}

export async function deleteAudit(id: string) {
  await api.delete(`/audits/${id}`);
}

export function exportAuditUrl(id: string, format: "xlsx" | "pdf") {
  return `/api/v1/audits/${id}/export?format=${format}`;
}

export function auditScreenshotUrl(id: string, state: string) {
  return `/api/v1/audits/${id}/screenshots/${state}`;
}

export type AuditDiffStatus = "new" | "fixed" | "improved" | "worsened" | "common";

export interface AuditDiffItem {
  check_id: string;
  title: string;
  status: AuditDiffStatus;
  current: Record<string, number>;
  baseline: Record<string, number>;
}

export interface AuditDiff {
  current_id: string;
  baseline_id: string | null;
  new_count: number;
  fixed_count: number;
  improved_count: number;
  worsened_count: number;
  common_count: number;
  items: AuditDiffItem[];
}

export async function getAuditDiff(id: string) {
  const { data } = await api.get<AuditDiff>(`/audits/${id}/diff`);
  return data;
}
