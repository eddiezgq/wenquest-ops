// Reading a folder the person points at (ADR-0049). Edge and Chrome give a handle that can be kept, so the next
// synchronisation needs no picking; other browsers hand over the files of a folder picked again. Read only.
const JUNK = /(^|\/)(\.|~\$|__MACOSX\/|Thumbs\.db$|desktop\.ini$)/i
export const canRemember = () => typeof window.showDirectoryPicker === 'function'

function store(mode, fn) {
  return new Promise((ok, no) => {
    const open = indexedDB.open('wq-folders', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('handles')
    open.onerror = () => no(open.error)
    open.onsuccess = () => {
      const rq = fn(open.result.transaction('handles', mode).objectStore('handles'))
      rq.onsuccess = () => { ok(rq.result); open.result.close() }
      rq.onerror = () => { no(rq.error); open.result.close() }
    }
  })
}
export const remember = (h) => store('readwrite', (s) => s.put(h, h.name)).catch(() => {})
export const recall = (name) => store('readonly', (s) => s.get(name)).catch(() => undefined)

export async function readHandle(handle) {
  const out = []
  async function walk(dir, path) {
    for await (const e of dir.values()) {
      const p = `${path}/${e.name}`
      if (JUNK.test(p)) continue
      if (e.kind === 'directory') await walk(e, p)
      else out.push({ path: p, file: await e.getFile() })
    }
  }
  await walk(handle, handle.name)
  return { name: handle.name, files: out }
}
export function readInput(list) {
  const files = [...list].map((file) => ({ path: file.webkitRelativePath || file.name, file })).filter((x) => !JUNK.test(x.path))
  return { name: (files[0]?.path || '').split('/')[0], files }
}
export async function sha256(file) {
  const d = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, '0')).join('')
}
// parts small enough for any proxy on the way
export function parts(files, most = 40, bytes = 40 * 1048576) {
  const out = []
  let size = 0
  for (const x of files) {
    if (!out.length || out.at(-1).length >= most || size + x.file.size > bytes) { out.push([]); size = 0 }
    out.at(-1).push(x); size += x.file.size
  }
  return out
}
