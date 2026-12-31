import { useState } from 'react'
import { cn } from 'cn'
import { FileIcon, UploadIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Field, FieldError } from '@/components/ui/field'
import { formatSize } from '@/lib/format'

export function FilePicker({ files, onChange, error, disabled }: {
  files: File[]
  onChange: (files: File[]) => void
  error?: string
  disabled?: boolean
}) {
  const [isOver, setIsOver] = useState(false)
  return (
    <Field data-invalid={!!error}>
      <span id="files-label" className="text-sm font-medium">Files</span>
      <label
        className={cn(
          'relative flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed border-input px-4 py-8 text-center transition-colors',
          'hover:border-primary hover:bg-primary/5 has-focus-visible:border-primary has-focus-visible:ring-[3px] has-focus-visible:ring-ring/50 has-disabled:pointer-events-none has-disabled:opacity-50',
          isOver && 'border-primary bg-primary/10',
          error && 'border-destructive',
        )}
        onDragOver={(event) => {
          event.preventDefault()
          setIsOver(true)
        }}
        onDragLeave={() => setIsOver(false)}
        onDrop={(event) => {
          event.preventDefault()
          setIsOver(false)
          if (!disabled) onChange([...files, ...event.dataTransfer.files])
        }}
      >
        <input
          type="file"
          multiple
          className="sr-only"
          disabled={disabled}
          aria-labelledby="files-label"
          aria-describedby="files-hint"
          aria-invalid={!!error}
          onChange={(event) => {
            onChange([...files, ...(event.target.files ?? [])])
            // So that the same file can be chosen again after it was removed.
            event.target.value = ''
          }}
        />
        <UploadIcon className={cn('size-7 text-primary transition-transform duration-300', isOver && '-translate-y-1')} />
        <span className="font-medium">{isOver ? 'Drop them here' : 'Drop files here, or click to choose'}</span>
        <span id="files-hint" className="text-sm text-muted-foreground">Up to 5 GB each</span>
      </label>
      {files.length > 0 && (
        <ul className="divide-y rounded-lg border bg-card text-sm">
          {files.map((file, index) => (
            <li key={index} className="flex items-center gap-3 py-1 pr-1 pl-3">
              <FileIcon className="size-4 shrink-0 text-primary" />
              <span className="min-w-0 flex-1 break-words">{file.name}</span>
              <span className="text-muted-foreground">{formatSize(file.size)}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                disabled={disabled}
                aria-label={`Remove ${file.name}`}
                onClick={() => onChange(files.filter((_, i) => i !== index))}
              >
                <XIcon />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <FieldError>{error}</FieldError>
    </Field>
  )
}
