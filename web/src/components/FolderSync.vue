<script setup>
// Point at a folder and the rest goes by itself (ADR-0049): everything new or changed is sent, read and classified,
// what is wrong with single files is named afterwards. The folder is kept in mind for the next synchronisation.
import { computed, inject, onBeforeUnmount, onMounted, ref } from 'vue'
import { Button } from 'frappe-ui'
import { api, apiForm } from '../api'
import { ago } from '../format'
import { t } from '../i18n'
import { canRemember, inside, opens, parts, readHandle, readInput, recall, remember, sha256, survey } from '../folder'

const props = defineProps({ types: { type: Object, required: true }, ai: { type: Boolean, default: false }, maxMb: { type: Number, default: 50 } })
const emit = defineEmits(['done'])
const ws = inject('workspace')
const canConfigure = computed(() => ws.value?.user.permissions.includes('qms:configure'))
const folders = ref([]), input = ref(null)
const plan = ref(null)                     // waiting for the person's agreement
const step = ref(''), error = ref(''), result = ref(null)
const sure = ref(true), specs = ref(true)
const left = ref(new Set()), open = ref(new Set()), tree = ref([]), old = ref([]), skipOld = ref(true)
let read = null
const isOut = (path) => [...left.value].some((d) => path === d || inside(path, d))
const chosen = computed(() => { void plan.value; return (read?.files || []).filter((x) => !isOut(x.path)) })
const size = (n) => (n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`)
const total = computed(() => chosen.value.reduce((s, x) => s + x.file.size, 0))
function flip(set, k) { const s = new Set(set.value); s.has(k) ? s.delete(k) : s.add(k); set.value = s }
function toggle(e) {                       // a whole subfolder: what was left out below it follows
  const s = new Set([...left.value].filter((d) => !inside(d, e.dir)))
  s.has(e.dir) ? s.delete(e.dir) : s.add(e.dir)
  if (!s.has(e.dir) && skipOld.value) old.value.filter((d) => inside(d, e.dir)).forEach((d) => s.add(d))
  left.value = s
}
function oldOnes() {
  const s = new Set(left.value)
  old.value.forEach((d) => (skipOld.value ? s.add(d) : s.delete(d)))
  left.value = s
}
const load = async () => { folders.value = (await api('/api/docs/folders')).folders }
onMounted(async () => {
  try { await load() } catch (e) { error.value = e.message; return }
  const due = folders.value.find((f) => f.synced_at && Date.now() - new Date(f.synced_at) > 3600e3)
  if (due) await quietly(due)
})

async function guard(fn) {
  error.value = ''
  try { await fn() } catch (e) {
    if (e.name === 'NotFoundError') error.value = t('The browser could not open this folder. It may have been moved or renamed, or its full path is too long for Windows: point at it again, or at a folder one level further down.')
    else if (e.name !== 'AbortError') error.value = e.message
  } finally { step.value = '' }
}
const pick = () => guard(async () => {
  if (!canRemember()) return input.value.click()
  const h = await window.showDirectoryPicker({ mode: 'read' })
  await remember(h)
  await readAndLook(h)
})
const picked = (e) => { const r = readInput(e.target.files); e.target.value = ''; if (r.files.length) guard(() => look(r)) }
const sync = (f, choose = false) => guard(async () => {
  asked = choose
  const h = canRemember() && await recall(f.name)
  if (!h) return canRemember() ? pick() : input.value.click()
  if (await h.queryPermission({ mode: 'read' }) !== 'granted' && await h.requestPermission({ mode: 'read' }) !== 'granted') {
    error.value = t('The browser was not allowed to read the folder.')
    return
  }
  await readAndLook(h)
})
async function readAndLook(h) {
  step.value = t('Reading the folder…')
  const r = await readHandle(h, (n) => { step.value = `${t('Reading the folder…')} ${n}` })
  if (!r.files.length && r.unread.length) throw Object.assign(new Error(), { name: 'NotFoundError' })
  await look(r)
}
let asked = false                          // the person wants to see the choice of subfolders again
async function look(r) {
  read = r; result.value = null; plan.value = null
  const seen = survey(r.files); tree.value = seen.tree; old.value = seen.old; open.value = new Set()
  const v = await api('/api/docs/folders', { method: 'POST', body: { name: r.name, names: r.files.map((x) => x.path) } })
  const rows = v.suggestions.map((s) => ({ ...s, take: s.sure }))
  const askSpecs = canConfigure.value && !v.controlled.includes('spec') && rows.some((s) => s.doc_type === 'spec')
  const first = !v.folder.synced_at
  left.value = new Set(v.folder.left_out)
  skipOld.value = first || old.value.some((d) => v.folder.left_out.includes(d))
  if (first) oldOnes()
  const ask = asked; asked = false
  if (ask) plan.value = { ...v, rows, askSpecs }
  else await start({ ...v, rows, askSpecs })          // by itself: the sure formats, without the old versions
}
const agree = () => guard(() => start(plan.value))
async function start(p) {
  const take = p.rows.filter((r) => r.take).map(({ shape, version, doc_type }) => ({ shape, version, doc_type }))
  if (take.length) await api('/api/docs/number-formats', { method: 'PUT', body: { formats: [...p.formats, ...take] } })
  if (p.askSpecs && specs.value) {
    const c = (await api('/api/doc-control')).types.spec
    await api('/api/doc-types/spec', { method: 'POST', body: { review_months: c?.review_months ?? null, training_days: c?.training_days ?? 30, controlled: true } })
  }
  plan.value = null
  await run(p)
  result.value = { ...result.value, shapes: take, specs: p.askSpecs && specs.value, old: old.value.filter((d) => isOut(d)).length }
  again(p.folder)
}
// what could not be opened or changed on the way is tried again by itself while the page is open
let timer = null, round = 0
function again(f) {
  clearTimeout(timer)
  const h = result.value?.retry
  if (!h) { round = 0; return }
  if (round >= 3 || !canRemember()) return
  round += 1
  timer = setTimeout(() => { step.value || plan.value ? again(f) : quietly(f) }, 60000 * round)
}
async function quietly(f) {                 // only where the browser may read the folder without asking
  const h = canRemember() && await recall(f.name)
  if (h && await h.queryPermission({ mode: 'read' }) === 'granted') await guard(() => readAndLook(h))
}
onBeforeUnmount(() => clearTimeout(timer))
// a broken connection: compare again and go on with what is missing
async function run(p, tries = 3) {
  try { await once(p) } catch (e) {
    if (!(e instanceof TypeError) || tries < 1) throw e
    step.value = t('The connection broke; going on in a moment…')
    await new Promise((ok) => setTimeout(ok, 5000))
    await run(p, tries - 1)
  }
}
async function once(p) {
  const files = [], big = [], mine = chosen.value
  const unread = new Set(read.unread.filter((x) => !isOut(x)))
  for (const [n, x] of mine.entries()) {
    step.value = t('Comparing {n} of {all} files…', { n: n + 1, all: mine.length })
    if (x.file.size > props.maxMb * 1048576) { big.push(x.path); continue }
    try { files.push({ path: x.path, size: x.file.size, sha256: x.sha ||= await sha256(x.file) }) } catch { unread.add(x.path) }
  }
  const v = await api(`/api/docs/folders/${p.folder.id}/compare`, { method: 'POST', body: { files, left_out: [...left.value], unread: [...unread] } })
  const want = new Set(v.send)
  const all = parts(mine.filter((x) => want.has(x.path)).sort((a, b) => a.file.size - b.file.size))      // documents before photos
  let imp = null, sent = 0, failed = 0, changed = false
  for (const [n, group] of all.entries()) {
    step.value = t('Sending {n} of {all} files…', { n: sent + group.length, all: want.size })
    const form = new FormData()
    const lost = []                        // changed or gone since it was compared
    for (const x of group) (await opens(x.file)) ? form.append('files', x.file, x.path) : lost.push(x.path)
    changed ||= lost.length > 0
    v.skipped.push(...lost.map((path) => ({ path, why: t('it changed while it was being sent; synchronise again') })))
    form.append('folder_id', p.folder.id); form.append('then_do', sure.value ? 'auto' : 'classify')
    form.append('label', t('Folder {name}', { name: p.folder.name }))
    if (imp) form.append('import_id', imp.id)
    const goesOn = n < all.length - 1 && (n + 1) % 30 !== 0        // an import holds about 1200 files at most
    if (goesOn) form.append('more', '1')
    if (lost.length === group.length && !imp) continue
    let r
    try { r = await apiForm('/api/docs/imports', form) } catch (e) {      // a part refused: named, and the rest goes on
      if (e instanceof TypeError || ++failed > 2) throw e
      const lostToo = new Set(lost)
      v.skipped.push(...group.filter((x) => !lostToo.has(x.path)).map((x) => ({ path: x.path, why: e.message })))
      continue
    }
    imp = goesOn ? r : null; sent += group.length - lost.length
  }
  // the last part did not arrive: comparing again closes the import, so what is there is read
  if (imp) await api(`/api/docs/folders/${p.folder.id}/compare`, { method: 'POST', body: { files, left_out: [...left.value], unread: [...unread] } })
  result.value = { ...v, sent, retry: unread.size > 0 || changed, skipped: [...v.skipped, ...big.map((path) => ({ path, why: t('too large') }))] }
  await load()
  if (sent) emit('done')
}
const did = computed(() => {                // what was decided by itself, and where to change it
  const r = result.value, out = []
  if (r?.shapes?.length) out.push(t('Number formats taken from the names: {list}.', { list: r.shapes.map((x) => x.shape + x.version).join(', ') }))
  if (r?.old) out.push(t('Left out: {n} subfolders of old versions.', { n: r.old }))
  if (r?.specs) out.push(t('Specifications need approval and have revisions, like procedures.'))
  return out.length ? [...out, t('To change this: Choose subfolders.')] : out
})
const base = (p) => p.split('/').slice(1).join('/')
</script>

<template>
  <section data-help="docs-folder" class="folder-sync wq-panel mb-5 p-5">
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="solid" icon-left="lucide-folder-open" :disabled="!!step" :label="t('Point at a folder')" @click="pick" />
      <input ref="input" type="file" webkitdirectory multiple class="sr-only" tabindex="-1" aria-hidden="true" @change="picked">
      <span class="wq-muted">{{ t('For example the SharePoint folder on this computer. It is only read; nothing in it changes.') }}</span>
    </div>
    <p class="wq-muted mt-2 max-w-4xl">{{ t('It starts at once and goes by itself: old versions are left out, the rest is sent, read and sorted. Files whose name and title block agree are confirmed in your name.') }} {{ ai ? t('The AI reads the ones the rules are not sure of. Nothing takes effect without a signature.') : t('Nothing takes effect without a signature.') }}</p>
    <p v-if="step" class="mt-3 text-base text-ink-gray-8" role="status">{{ step }}</p>
    <p v-if="error" class="wq-error mt-3" role="alert">{{ error }}</p>

    <div v-if="plan" class="mt-4">
      <h2 class="wq-h2">{{ t('{name}: {n} files', { name: plan.folder.name, n: read.files.length }) }}</h2>
      <details v-if="read.unread.length" class="mb-3 text-base"><summary class="cursor-pointer text-ink-amber-7">{{ t('{n} could not be opened and are left out; the others go on.', { n: read.unread.length }) }}</summary>
        <p class="wq-muted mt-1 max-w-3xl">{{ t('Usually the full path is longer than Windows allows, or the file is only in the cloud. Download it from SharePoint in the browser and drop it below.') }}</p>
        <ul class="ms-5 mt-1 max-h-60 list-disc overflow-auto text-sm"><li v-for="x in read.unread" :key="x">{{ base(x) }}</li></ul></details>
      <div v-if="tree.length" class="mb-4" data-help="folder-parts">
        <p class="wq-muted mb-2 max-w-3xl">{{ t('Tick what belongs in the library. Photos and scans of records take much room and are not needed here.') }}</p>
        <div class="max-h-96 overflow-auto rounded-3 border border-outline-gray-2"><table class="wq-table text-sm"><tbody>
          <template v-for="e in tree" :key="e.dir">
            <tr><td class="w-8"><input type="checkbox" class="form-checkbox" :checked="!isOut(e.dir)" :aria-label="e.name" @change="toggle(e)"></td>
              <td><button v-if="e.children.length" type="button" class="me-1 inline-flex align-middle" :aria-expanded="open.has(e.dir)" :aria-label="t('Subfolders of {name}', { name: e.name })" @click="flip(open, e.dir)"><span :class="open.has(e.dir) ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-4" /></button>{{ e.name }}</td>
              <td class="whitespace-nowrap text-right">{{ t('{n} files', { n: e.files }) }}</td><td class="whitespace-nowrap text-right">{{ size(e.bytes) }}</td></tr>
            <template v-if="open.has(e.dir)"><tr v-for="c in e.children" :key="c.dir"><td></td>
              <td class="ps-8"><label class="flex items-center gap-2"><input type="checkbox" class="form-checkbox" :checked="!isOut(c.dir)" :disabled="left.has(e.dir)" @change="toggle(c)">{{ c.name }}</label></td>
              <td class="whitespace-nowrap text-right text-ink-gray-6">{{ t('{n} files', { n: c.files }) }}</td><td class="whitespace-nowrap text-right text-ink-gray-6">{{ size(c.bytes) }}</td></tr></template>
          </template></tbody></table></div>
        <label v-if="old.length" class="mt-2 flex items-start gap-2 text-base"><input v-model="skipOld" type="checkbox" class="form-checkbox mt-0.5" @change="oldOnes"><span>{{ t('Leave out the {n} subfolders named obsolete, archive or old.', { n: old.length }) }}</span></label>
        <p class="mt-2 text-base font-medium" :class="total > 2e9 ? 'text-ink-amber-7' : 'text-ink-gray-9'">{{ t('Chosen: {n} files, {size}', { n: chosen.length, size: size(total) }) }}</p>
      </div>
      <template v-if="plan.rows.length">
        <p class="wq-muted mb-2 max-w-3xl">{{ t('This is how the numbers in the file names look. Correct what is wrong: # is a digit, @ a letter, * the rest.') }}</p>
        <div class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th></th><th>{{ t('Number') }}</th><th>{{ t('Version') }}</th><th>{{ t('Type') }}</th><th class="text-right">{{ t('Files') }}</th><th>{{ t('For example') }}</th></tr></thead>
          <tbody><tr v-for="r in plan.rows" :key="r.shape + r.files">
            <td><input v-model="r.take" type="checkbox" class="form-checkbox" :aria-label="r.shape"></td>
            <td><input v-model="r.shape" class="wq-input w-32 font-mono" :aria-label="t('Number')"></td>
            <td><input v-model="r.version" class="wq-input w-20 font-mono" :aria-label="t('Version')"></td>
            <td><select v-model="r.doc_type" class="wq-select" :aria-label="t('Type')"><option v-for="(l, k) in types" :key="k" :value="k">{{ l }}</option></select></td>
            <td class="text-right">{{ r.files }}</td><td class="max-w-80 truncate" :title="r.examples.join('\n')">{{ r.examples[0] }}</td></tr></tbody></table></div>
      </template>
      <p v-else-if="!plan.formats.length" class="wq-muted mb-2">{{ t('The file names carry no numbers; they are read from the files as far as possible.') }}</p>
      <label class="mt-3 flex items-start gap-2 text-base"><input v-model="sure" type="checkbox" class="form-checkbox mt-0.5"><span>{{ t('Confirm in my name the files whose name and title block give the same number and version. The others wait for a look.') }}</span></label>
      <label v-if="plan.askSpecs" class="mt-2 flex items-start gap-2 text-base"><input v-model="specs" type="checkbox" class="form-checkbox mt-0.5"><span>{{ t('Specifications need approval and have revisions, like procedures.') }}</span></label>
      <div class="mt-3 flex gap-2"><Button variant="solid" :disabled="!!step || !chosen.length" :label="t('Agree and start')" @click="agree" /><Button variant="ghost" :disabled="!!step" :label="t('Cancel')" @click="plan = null" /></div>
    </div>

    <div v-if="result" class="mt-4 text-base" data-help="folder-result">
      <p class="font-medium text-ink-gray-9">{{ t('{sent} sent, {same} unchanged.', { sent: result.sent, same: result.same }) }}
        <template v-if="result.sent">{{ t('They are being read; Imports shows how far they are.') }} <RouterLink to="/documents/in-force" class="wq-link">{{ t('Then: the list to sign') }}</RouterLink></template></p>
      <p v-if="did.length" class="mt-1 text-ink-gray-7">{{ did.join(' ') }}</p>
      <p v-if="result.retry && canRemember()" class="mt-1 text-ink-gray-7">{{ t('What could not be opened is tried again by itself while this page is open.') }}</p>
      <details v-if="result.in_force.length" open class="mt-2"><summary class="cursor-pointer text-ink-amber-7">{{ t('{n} changed in the folder, but are under control here. They were not taken: bring each in as a new revision.', { n: result.in_force.length }) }}</summary>
        <ul class="ms-5 mt-1 list-disc text-sm"><li v-for="x in result.in_force" :key="x.path"><RouterLink :to="`/documents/${x.id}`" class="wq-link">{{ x.name }}</RouterLink> <span class="text-ink-gray-5">{{ base(x.path) }}</span></li></ul></details>
      <details v-if="result.gone.length" class="mt-2"><summary class="cursor-pointer text-ink-gray-7">{{ t('{n} are no longer in the folder. They stay in the library.', { n: result.gone.length }) }}</summary>
        <ul class="ms-5 mt-1 list-disc text-sm"><li v-for="x in result.gone" :key="x.path"><RouterLink :to="`/documents/${x.id}`" class="wq-link">{{ base(x.path) }}</RouterLink></li></ul></details>
      <details v-if="result.skipped.length" open class="mt-2"><summary class="cursor-pointer text-ink-amber-7">{{ t('{n} not taken, and why. Put them right and synchronise again; only these are sent then.', { n: result.skipped.length }) }}</summary>
        <ul class="ms-5 mt-1 max-h-80 list-disc overflow-auto text-sm"><li v-for="x in result.skipped" :key="x.path">{{ base(x.path) }}: {{ x.why }}</li></ul></details>
    </div>

    <ul v-if="folders.length && !plan" class="mt-4 divide-y divide-outline-gray-1 border-t border-outline-gray-1 text-base">
      <li v-for="f in folders" :key="f.id" class="flex flex-wrap items-center gap-3 py-2"><span class="lucide-folder size-4 text-ink-gray-5" /><span class="font-medium text-ink-gray-9">{{ f.name }}</span>
        <span class="wq-muted">{{ t('{n} documents', { n: f.documents }) }}<template v-if="f.synced_at"> · {{ t('last synchronised {when}', { when: ago(f.synced_at) }) }}</template></span>
        <Button class="ms-auto" size="sm" variant="ghost" :disabled="!!step" :label="t('Choose subfolders')" @click="sync(f, true)" />
        <Button size="sm" icon-left="lucide-refresh-cw" :disabled="!!step" :label="t('Synchronise')" @click="sync(f)" /></li></ul>
  </section>
</template>
