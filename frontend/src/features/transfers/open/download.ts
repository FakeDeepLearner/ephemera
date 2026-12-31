/** Storage sends the file as an attachment, so the page stays open. */
export function startDownload(url: string) {
  window.location.assign(url)
}

/** One hidden frame per file. Following links in a loop would cancel all but the last one. */
export function startDownloads(urls: string[]) {
  for (const url of urls) {
    const frame = document.createElement('iframe')
    frame.hidden = true
    frame.src = url
    document.body.append(frame)
  }
}
