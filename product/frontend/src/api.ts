export type Role = 'owner' | 'analyst' | 'viewer'
export type Identity = { subject: string; display_name: string; auth_mode: 'development'|'account'; application_role?:'ADMIN'|'USER'; username?:string|null; email?:string|null; must_change_password?:boolean }
export type Workspace = { id: string; name: string; role: Role; created_at: string }

export class ApiError extends Error {
  status: number
  correlationId: string
  fieldErrors: { field: string; message: string }[]
  constructor(status: number, message: string, correlationId = '', fieldErrors: { field: string; message: string }[] = []) {
    super(message)
    this.status = status
    this.correlationId = correlationId
    this.fieldErrors = fieldErrors
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, { ...options, credentials: 'same-origin',
      headers: { ...(options.body && !(options.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}), ...options.headers } })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'API lokal belum dapat dihubungi. Pastikan backend sudah berjalan.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as { message?: string; correlation_id?: string; field_errors?: { field: string; message: string }[] }
    throw new ApiError(response.status, body.message ?? 'Permintaan belum berhasil. Silakan coba lagi.',
      body.correlation_id ?? response.headers.get('X-Correlation-ID') ?? '', body.field_errors ?? [])
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const roleLabels: Record<Role, string> = { owner: 'Pemilik', analyst: 'Analis', viewer: 'Pembaca' }

// Boundary untuk M05/M06. Tidak membuat snapshot atau angka default di client.
export type AnalyticsState<T> =
  | { status: 'no_dataset' }
  | { status: 'pending' | 'running'; snapshotId: string }
  | { status: 'ready'; snapshotId: string; data: T }
  | { status: 'empty'; snapshotId: string }
  | { status: 'unavailable'; reason: string }
  | { status: 'error'; message: string; correlationId: string }
