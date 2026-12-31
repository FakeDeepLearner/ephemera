import { ApiError } from '@/lib/server/api'
import { errorMessage } from '@/lib/forms/form-errors'
import { addFiles, completeTransfer, deleteTransfer, getTransfer, removeFile } from '@/features/transfers/api'

const MAX_FILE_SIZE = 5 * 1024 ** 3
const MAX_AT_ONCE = 3
// Django hands out addresses that work for an hour.
const ADDRESS_LIFETIME_MS = 60 * 60 * 1000

/** What's wrong with a file, or null. The same rules as Django's. */
export function fileProblem(file: File): string | null {
  if (file.size === 0) return `"${file.name}" is empty.`
  if (file.size > MAX_FILE_SIZE) return `"${file.name}" is larger than 5 GB.`
  if (file.name.length > 255) return `"${file.name.slice(0, 40)}…" has too long a name.`
  return null
}

class StorageError extends Error {
  readonly status: number
  constructor(status: number) {
    super('The upload failed.')
    this.status = status
  }
}

/** Sends one file to storage. XMLHttpRequest, because fetch can't report the progress. */
function putFile(url: string, file: File, signal: AbortSignal, onProgress: (sent: number) => void) {
  return new Promise<void>((resolve, reject) => {
    const request = new XMLHttpRequest()
    request.open('PUT', url)
    request.upload.onprogress = (event) => onProgress(event.loaded)
    request.onload = () =>
      request.status >= 200 && request.status < 300 ? resolve() : reject(new StorageError(request.status))
    request.onerror = () => reject(new StorageError(0))
    request.onabort = () => reject(new StorageError(0))
    signal.addEventListener('abort', () => request.abort(), { once: true })
    // A Blob without a type, so that the browser adds no Content-Type header.
    request.send(new Blob([file]))
  })
}

export interface UploadItem {
  fileId: string
  url: string
  /** When Django handed out the address. */
  issuedAt: number
  file: File
  sent: number
  state: 'waiting' | 'sending' | 'sent' | 'failed'
}

export interface UploadState {
  /** `stuck`: some files failed. `unconfirmed`: they all arrived, but Django doesn't know yet. */
  phase: 'sending' | 'stuck' | 'confirming' | 'unconfirmed' | 'done' | 'cancelled'
  items: UploadItem[]
  error: string | null
}

interface Options {
  transferId: string
  uploads: { file_id: string; upload_url: string }[]
  /** In the order they were sent to Django, which is the order of `uploads`. */
  files: File[]
  /** The transfer didn't exist before, so cancelling deletes it. */
  isNew: boolean
  notifyRecipients?: boolean
  /** Unfinished uploads from an earlier visit. These files take their place. */
  replaces?: string[]
}

/** Uploads files to storage and then tells Django, which emails the recipients only at that point. */
export class UploadSession {
  private state: UploadState
  private readonly listeners = new Set<() => void>()
  private readonly abort = new AbortController()
  private readonly renewed = new Set<File>()
  private replaces: string[]
  private readonly options: Options

  constructor(options: Options) {
    this.options = options
    this.replaces = options.replaces ?? []
    this.state = {
      phase: 'sending',
      error: null,
      // Matched by position, because two files can have the same name.
      items: options.uploads.map(({ file_id, upload_url }, index) => ({
        fileId: file_id,
        url: upload_url,
        issuedAt: Date.now(),
        file: options.files[index],
        sent: 0,
        state: 'waiting',
      })),
    }
  }

  get isNew() {
    return this.options.isNew
  }

  readonly getState = () => this.state
  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }

  start() {
    this.fill()
  }

  /** Sends the files that failed again. The others stay. */
  retryFiles() {
    this.set({
      phase: 'sending',
      error: null,
      items: this.state.items.map((item) => (item.state === 'failed' ? { ...item, state: 'waiting', sent: 0 } : item)),
    })
    this.fill()
  }

  /** Tells Django that the files are there. Also for another try after a lost connection. */
  async confirm() {
    const { transferId, notifyRecipients = false } = this.options
    this.set({ phase: 'confirming', error: null })
    try {
      while (this.replaces.length > 0) {
        await removeFile(this.replaces[0]).catch(ignoreMissing)
        this.replaces = this.replaces.slice(1)
      }
      await completeTransfer(transferId, notifyRecipients)
      this.set({ phase: 'done' })
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) return this.markMissing(error.message)
      // The answer to an earlier try may have been lost, and then there's nothing left to do.
      if (error instanceof ApiError && error.status === 403 && (await this.isConfirmed())) {
        return this.set({ phase: 'done' })
      }
      this.set({ phase: 'unconfirmed', error: errorMessage(error) })
    }
  }

  /** Stops, and removes what was already saved. Throws if that didn't work. */
  async cancel() {
    this.stop()
    if (this.options.isNew) await deleteTransfer(this.options.transferId).catch(ignoreMissing)
    else for (const { fileId } of this.state.items) await removeFile(fileId).catch(ignoreMissing)
  }

  /** Stops without removing anything, for when the page is left. */
  stop() {
    this.abort.abort()
    if (this.state.phase !== 'done') this.set({ phase: 'cancelled' })
  }

  private set(change: Partial<UploadState>) {
    this.state = { ...this.state, ...change }
    this.listeners.forEach((listener) => listener())
  }

  private setItem(file: File, change: Partial<UploadItem>) {
    this.set({ items: this.state.items.map((item) => (item.file === file ? { ...item, ...change } : item)) })
  }

  /** Starts waiting files up to the limit, and finishes once nothing is left to send. */
  private fill() {
    if (this.abort.signal.aborted) return
    const { items } = this.state
    const free = MAX_AT_ONCE - items.filter((item) => item.state === 'sending').length
    const next = items.filter((item) => item.state === 'waiting').slice(0, free)
    next.forEach((item) => void this.send(item))
    if (next.length > 0 || items.some((item) => item.state === 'sending')) return
    if (items.every((item) => item.state === 'sent')) void this.confirm()
    else this.set({ phase: 'stuck', error: "Some files didn't arrive. Nobody has been told about them yet." })
  }

  private async send({ file, url, fileId, issuedAt }: UploadItem) {
    this.setItem(file, { state: 'sending', sent: 0 })
    try {
      await putFile(url, file, this.abort.signal, (sent) => this.setItem(file, { sent }))
      this.setItem(file, { state: 'sent', sent: file.size })
    } catch (error) {
      if (this.abort.signal.aborted) return
      // Files of a large transfer wait for their turn, so an address can expire before it's used.
      // Its age counts too, because a browser hides the 403 if storage sends it without CORS headers.
      const isOld = Date.now() - issuedAt >= ADDRESS_LIFETIME_MS
      const isRefused = error instanceof StorageError && error.status === 403 && !this.renewed.has(file)
      const isExpired = isOld || isRefused
      if (!isExpired || !(await this.renew(file, fileId))) this.setItem(file, { state: 'failed' })
    }
    this.fill()
  }

  /** Gets a new address by adding the file again. The old entry goes last, because a transfer
      can't lose its only file. */
  private async renew(file: File, oldId: string): Promise<boolean> {
    this.renewed.add(file)
    try {
      const { uploads: [upload] } = await addFiles(this.options.transferId, [file])
      this.replaces = [...this.replaces, oldId]
      this.setItem(file, { fileId: upload.file_id, url: upload.upload_url, issuedAt: Date.now(), state: 'waiting', sent: 0 })
      return true
    } catch {
      return false
    }
  }

  /** Django names the files that aren't in storage. */
  private markMissing(message: string) {
    const isNamed = ({ file }: UploadItem) => message.includes(file.name)
    const anyNamed = this.state.items.some(isNamed)
    this.set({
      phase: 'stuck',
      error: message,
      items: this.state.items.map((item) => (!anyNamed || isNamed(item) ? { ...item, state: 'failed' } : item)),
    })
  }

  private async isConfirmed(): Promise<boolean> {
    try {
      const { transfer: { files } } = await getTransfer(this.options.transferId)
      const ids = new Set(this.state.items.map((item) => item.fileId))
      const ours = files.filter((file) => ids.has(file.file_id))
      return ours.length === ids.size && ours.every((file) => file.uploaded_at !== null)
    } catch {
      return false
    }
  }
}

/** Already gone is as good as removed. */
function ignoreMissing(error: unknown) {
  if (!(error instanceof ApiError && error.status === 404)) throw error
}
