import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { CircleAlert, RefreshCw, X } from 'lucide-react'
import type { ApiError } from './api'

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const returnFocus = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null)
  useEffect(() => {
    const element = ref.current!
    element.showModal()
    return () => {
      element.close()
      const target = returnFocus.current?.isConnected ? returnFocus.current
        : document.querySelector<HTMLButtonElement>('.mobile-toggle')
      target?.focus({ preventScroll: true })
    }
  }, [])
  return <dialog ref={ref} className="dialog" aria-label={title} onCancel={(event) => {
    event.preventDefault(); onClose()
  }} onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <div className="dialog-heading"><h2>{title}</h2><button className="icon-button" onClick={onClose}
      aria-label="Tutup dialog"><X size={20} /></button></div>{children}
  </dialog>
}

export function ErrorNotice({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  return <div className="error-notice" role="alert"><CircleAlert size={21} /><div>
    <strong>Permintaan belum berhasil</strong><p>{error.message}</p>
    {!!error.fieldErrors?.length && <ul>{error.fieldErrors.map((item, i) => <li key={i}>{item.message}</li>)}</ul>}
    {error.correlationId && <small>ID penelusuran: {error.correlationId}</small>}
    {onRetry && <button className="text-button" onClick={onRetry}>Coba lagi <RefreshCw size={14} /></button>}
  </div></div>
}
