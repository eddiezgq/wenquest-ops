<script setup>
// Point at a folder and start (ADR-0049): agree to the number formats its names show, then everything that is new or
// changed is sent, read and classified. The folder is kept in mind for the next synchronisation.
import { computed, inject, onMounted, ref } from 'vue'
import { Button } from 'frappe-ui'
import { api, apiForm } from '../api'
import { ago } from '../format'
import { t } from '../i18n'
import { canRemember, inside, parts, readHandle, readInput, recall, remember, sha256, survey } from '../folder'

const props = defineProps({ types: { type: Object, required: true }, maxMb: { type: Number, default: 50 } })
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
onMounted(() => load().catch((e) => { error.value = e.message }))

async function guard(fn) {
  error.value = ''
  try { await fn() } catch (e) { if (e.name !== 'AbortError') error.value = e.message } finally { step.value = '' }
}
const pick = () => guard(async () => {
  if (!canRemember()) return input.value.click()
  const h = await window.showDirectoryPicker({ mode: 'read' })
  await remember(h)
  step.value = t('Reading the folder…')
  await look(await readHandle(h))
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
  step.value = t('Reading the folder…')
  await look(await readHandle(h))
})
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
  const ask = first || asked || rows.some((s) => s.sure); asked = false
  if (ask) plan.value = { ...v, rows, askSpecs }
  else await run(v)
}
const agree = () => guard(async () => {
  const p = plan.value
  const take = p.rows.filter((r) => r.take).map(({ shape, version, doc_type }) => ({ shape, version, doc_type }))
  if (take.length) await api('/api/docs/number-formats', { method: 'PUT', body: { formats: [...p.formats, ...take] } })
  if (p.askSpecs && specs.value) {
    const c = (await api('/api/doc-control')).types.spec
    await api('/api/doc-types/spec', { method: 'POST', body: { review_months: c?.review_months ?? null, training_days: c?.training_days ?? 30, controlled: true } })
  }
  plan.value = null
  await run(p)
})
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
  for (const [n, x] of mine.entries()) {
    step.value = t('Comparing {n} of {all} files…', { n: n + 1, all: mine.length })
    if (x.file.size > props.maxMb * 1048576) { big.push(x.path); continue }
    files.push({ path: x.path, size: x.file.size, sha256: x.sha ||= await sha256(x.file) })
  }
  const v = await api(`/api/docs/folders/${p.folder.id}/compare`, { method: 'POST', body: { files, left_out: [...left.value] } })
  const want = new Set(v.send)
  const all = parts(mine.filter((x) => want.has(x.path)))
  let imp = null, sent = 0
  for (const [n, group] of all.entries()) {
    step.value = t('Sending {n} of {all} files…', { n: sent + group.length, all: want.size })
    const form = new FormData()
    for (const x of group) form.append('files', x.file, x.path)
    form.append('folder_id', p.folder.id); form.append('then_do', sure.value ? 'confirm' : 'classify')
    form.append('label', t('Folder {name}', { name: p.folder.name }))
    if (imp) form.append('import_id', imp.id)
    const goesOn = n < all.length - 1 && (n + 1) % 30 !== 0        // an import holds about 1200 files at most
    if (goesOn) form.append('more', '1')
    const r = await apiForm('/api/docs/imports', form)
    imp = goesOn ? r : null; sent += group.length
  }
  result.value = { ...v, sent, skipped: [...v.skipped, ...big.map((path) => ({ path, why: t('too large') }))] }
  await load()
  if (sent) emit('done')
}
const base = (p) => p.split('/').slice(1).join('/')
</script>

<template>
  <section data-help="docs-folder" class="folder-sync wq-panel mb-5 p-5">
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="solid" icon-left="lucide-folder-open" :disabled="!!step" :label="t('Point at a folder')" @click="pick" />
      <input ref="input" type="file" webkitdirectory multiple class="sr-only" tabindex="-1" aria-hidden="true" @change="picked">
      <span class="wq-muted">{{ t('For example the SharePoint folder on this computer. It is only read; nothing in it changes.') }}</span>
    </div>
    <p v-if="step" class="mt-3 text-base text-ink-gray-8" role="status">{{ step }}</p>
    <p v-if="error" class="wq-error mt-3" role="alert">{{ error }}</p>

    <div v-if="plan" class="mt-4">
      <h2 class="wq-h2">{{ t('{name}: {n} files', { name: plan.folder.name, n: read.files.length }) }}</h2>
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
      <details v-if="result.in_force.length" open class="mt-2"><summary class="cursor-pointer text-ink-amber-7">{{ t('{n} changed in the folder, but are under control here. They were not taken: bring each in as a new revision.', { n: result.in_force.length }) }}</summary>
        <ul class="ms-5 mt-1 list-disc text-sm"><li v-for="x in result.in_force" :key="x.path"><RouterLink :to="`/documents/${x.id}`" class="wq-link">{{ x.name }}</RouterLink> <span class="text-ink-gray-5">{{ base(x.path) }}</span></li></ul></details>
      <details v-if="result.gone.length" class="mt-2"><summary class="cursor-pointer text-ink-gray-7">{{ t('{n} are no longer in the folder. They stay in the library.', { n: result.gone.length }) }}</summary>
        <ul class="ms-5 mt-1 list-disc text-sm"><li v-for="x in result.gone" :key="x.path"><RouterLink :to="`/documents/${x.id}`" class="wq-link">{{ base(x.path) }}</RouterLink></li></ul></details>
      <details v-if="result.skipped.length" class="mt-2"><summary class="cursor-pointer text-ink-gray-7">{{ t('{n} not taken', { n: result.skipped.length }) }}</summary>
        <ul class="ms-5 mt-1 list-disc text-sm"><li v-for="x in result.skipped" :key="x.path">{{ base(x.path) }}: {{ x.why }}</li></ul></details>
    </div>

    <ul v-if="folders.length && !plan" class="mt-4 divide-y divide-outline-gray-1 border-t border-outline-gray-1 text-base">
      <li v-for="f in folders" :key="f.id" class="flex flex-wrap items-center gap-3 py-2"><span class="lucide-folder size-4 text-ink-gray-5" /><span class="font-medium text-ink-gray-9">{{ f.name }}</span>
        <span class="wq-muted">{{ t('{n} documents', { n: f.documents }) }}<template v-if="f.synced_at"> · {{ t('last synchronised {when}', { when: ago(f.synced_at) }) }}</template></span>
        <Button class="ms-auto" size="sm" variant="ghost" :disabled="!!step" :label="t('Choose subfolders')" @click="sync(f, true)" />
        <Button size="sm" icon-left="lucide-refresh-cw" :disabled="!!step" :label="t('Synchronise')" @click="sync(f)" /></li></ul>
  </section>
</template>
