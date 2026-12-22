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
      let rq
      try { rq = fn(open.result.transaction('handles', mode).objectStore('handles')) } catch (e) { open.result.close(); return no(e) }
      rq.onsuccess = () => { ok(rq.result); open.result.close() }
      rq.onerror = () => { no(rq.error); open.result.close() }
    }
  })
}
export const remember = (h) => store('readwrite', (s) => s.put(h, h.name)).catch(() => {})
export const recall = (name) => store('readonly', (s) => s.get(name)).catch(() => undefined)

// One file or subfolder the browser cannot open (a path too long for Windows, a file only in the cloud) is noted in
// `unread` and the rest goes on; only the chosen folder itself has to open.
export async function readHandle(handle, seen = () => {}) {
  const files = [], unread = []
  async function walk(dir, path) {
    for await (const e of dir.values()) {
      const p = `${path}/${e.name}`
      if (JUNK.test(p)) continue
      try {
        if (e.kind === 'directory') await walk(e, p)
        else files.push({ path: p, file: await e.getFile() })
      } catch { unread.push(p) }
      if (files.length % 50 === 0) seen(files.length)
    }
  }
  await walk(handle, handle.name)
  return { name: handle.name, files, unread }
}
export function readInput(list) {
  const files = [...list].map((file) => ({ path: file.webkitRelativePath || file.name, file })).filter((x) => !JUNK.test(x.path))
  return { name: (files[0]?.path || '').split('/')[0], files, unread: [] }
}
export const opens = (file) => file.slice(0, 1).arrayBuffer().then(() => true, () => false)
export async function sha256(file) {
  const d = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, '0')).join('')
}
const OLD = /(^|[\s_.-])(obsolete|archived?|superseded|old( versions?)?|作废|旧版(本)?|存档)([\s_.-]|$)/i
export const inside = (path, dir) => path.startsWith(dir + '/')
// the first two levels of subfolders with what is in them, and every folder that is named as holding old versions
export function survey(files) {
  const top = new Map(), old = new Set()
  for (const x of files) {
    const seg = x.path.split('/').slice(0, -1)
    for (let n = 1; n < seg.length; n++) {
      const dir = seg.slice(0, n + 1).join('/')
      if (OLD.test(seg[n])) { old.add(dir); break }
    }
    for (const n of [2, 3]) {
      if (seg.length < n) continue
      const dir = seg.slice(0, n).join('/')
      const level = n === 2 ? top : top.get(seg.slice(0, 2).join('/')).children
      if (!level.has(dir)) level.set(dir, { dir, name: seg[n - 1], files: 0, bytes: 0, children: new Map() })
      const e = level.get(dir); e.files++; e.bytes += x.file.size
    }
  }
  const list = (m) => [...m.values()].map((e) => ({ ...e, children: list(e.children) })).sort((a, b) => a.name.localeCompare(b.name))
  return { tree: list(top), old: [...old] }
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
