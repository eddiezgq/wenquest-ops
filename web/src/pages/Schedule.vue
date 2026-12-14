<script setup>
// The scheduling board (ADR-0036): one row per work centre, each operation a bar; drag a bar to move it (15-minute
// steps). Conflicts are worked out by code and shown, not blocked. Progress comes from the shop floor's work reports.
import { computed, ref, onMounted } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const v = ref(null)
const error = ref('')
const from = ref(new Date(new Date().setUTCHours(0, 0, 0, 0)).toISOString())
const PX_H = 24                                   // pixels per hour
const drag = ref(null)
const show = ref(false)
const f = ref({ part: '', item_code: '', qty: 1, due: '', ops: [{ operation: '', work_center: '', minutes: '' }] })
const won = ref({ id: '', qty: '', due: '' })

async function load() { try { v.value = await api(`/api/schedule?start=${encodeURIComponent(from.value)}&days=7`) } catch (e) { error.value = e.message } }
onMounted(load)
async function act(fn) { error.value = ''; try { v.value = await fn() } catch (e) { error.value = e.message } }
const t0 = computed(() => new Date(v.value?.from || from.value).getTime())
const width = computed(() => (v.value?.days || 7) * 24 * PX_H)
const x = (iso) => ((new Date(iso).getTime() - t0.value) / 3600000) * PX_H
const bad = computed(() => new Set((v.value?.conflicts || []).filter((c) => c.kind !== 'unscheduled').flatMap((c) => c.ops)))
const unscheduled = computed(() => Object.values(v.value?.rows || {}).flat().filter((o) => !o.start))
const days = computed(() => Array.from({ length: v.value?.days || 7 }, (_, i) => new Date(t0.value + i * 86400000)))

function down(ev, o) { if (!v.value.can_edit) return; ev.target.setPointerCapture(ev.pointerId); drag.value = { id: o.id, x0: ev.clientX, dx: 0, start: o.start } }
function moveDrag(ev) { if (drag.value) drag.value.dx = ev.clientX - drag.value.x0 }
function up() {
  const d = drag.value; drag.value = null
  if (!d || Math.abs(d.dx) < 3) return
  const start = new Date(new Date(d.start).getTime() + (d.dx / PX_H) * 3600000).toISOString()
  act(() => api(`/api/schedule/ops/${d.id}/move`, { method: 'POST', body: { start, from: from.value, days: 7 } }))
}
const place = (o) => act(() => api(`/api/schedule/ops/${o.id}/move`, { method: 'POST', body: { start: from.value, from: from.value } }))
const apply = () => act(() => api('/api/schedule/apply', { method: 'POST', body: { start: new Date().toISOString() } }))
async function create() {
  error.value = ''
  try {
    await api('/api/schedule/jobs', { method: 'POST', body: { part: f.value.part, item_code: f.value.item_code, qty: Number(f.value.qty), due: f.value.due || null, operations: f.value.ops.map((o) => ({ ...o, minutes: Number(o.minutes) })) } })
    show.value = false; await load()
  } catch (e) { error.value = e.message }
}
async function fromWon() {
  error.value = ''
  try { await api('/api/schedule/jobs', { method: 'POST', body: { estimate_id: Number(won.value.id), qty: Number(won.value.qty), due: won.value.due || null } }); await load() } catch (e) { error.value = e.message }
}
function shift(daysBy) { from.value = new Date(t0.value + daysBy * 86400000).toISOString(); load() }
const hhmm = (iso) => (iso ? iso.slice(5, 16).replace('T', ' ') : '')
</script>

<template>
  <PageTop :title="t('Scheduling board')">
    <Button v-if="v?.can_edit" :label="t('New job')" icon-left="lucide-plus" @click="show = !show" />
    <Button v-if="v?.can_edit" variant="solid" :label="t('Schedule all from now (suggestion)')" @click="apply" />
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <form v-if="show" class="wq-panel mb-5 p-5 text-sm" @submit.prevent="create">
      <div class="mb-3 grid gap-2 md:grid-cols-4">
        <label class="wq-field">{{ t('Part') }}<input v-model="f.part" class="wq-input"></label>
        <label class="wq-field">{{ t('Item code') }}<input v-model="f.item_code" class="wq-input"></label>
        <label class="wq-field">{{ t('Quantity') }}<input v-model="f.qty" class="wq-input" inputmode="numeric"></label>
        <label class="wq-field">{{ t('Due') }}<input v-model="f.due" type="date" class="wq-input"></label>
      </div>
      <div v-for="(o, i) in f.ops" :key="i" class="mb-2 flex flex-wrap gap-2">
        <span class="w-6 self-center">{{ i + 1 }}</span>
        <input v-model="o.operation" class="wq-input w-40" :placeholder="t('Shop operation')">
        <input v-model="o.work_center" class="wq-input w-40" :placeholder="t('Work centre')">
        <input v-model="o.minutes" class="wq-input w-28" inputmode="decimal" :placeholder="t('Minutes')">
      </div>
      <div class="flex gap-2"><Button :label="t('Add a step')" @click="f.ops.push({ operation: '', work_center: '', minutes: '' })" /><Button type="submit" variant="solid" :label="t('Save')" /></div>
      <div v-if="v.won.length" class="mt-4 flex flex-wrap items-end gap-2 border-t border-outline-gray-1 pt-3">
        <label class="wq-field">{{ t('From a won estimate') }}<select v-model="won.id" class="wq-select"><option value="" /><option v-for="e in v.won" :key="e.id" :value="e.id">{{ e.name }} {{ e.part }}</option></select></label>
        <label class="wq-field">{{ t('Quantity') }}<select v-model="won.qty" class="wq-select"><option v-for="q in (v.won.find((e) => e.id == won.id)?.quantities || [])" :key="q" :value="q">{{ q }}</option></select></label>
        <label class="wq-field">{{ t('Due') }}<input v-model="won.due" type="date" class="wq-input"></label>
        <Button :label="t('Make the job')" :disabled="!won.id || !won.qty" @click="fromWon" />
      </div>
    </form>
    <section data-help="schedule-board" class="wq-panel mb-5 p-5 text-sm">
      <div class="mb-2 flex items-center gap-2"><Button size="sm" label="‹" @click="shift(-7)" /><span>{{ hhmm(v.from) }}</span><Button size="sm" label="›" @click="shift(7)" />
        <span class="wq-muted">{{ t('Times run on a continuous clock; shift calendars come later.') }}</span></div>
      <p v-if="!v.work_centers.length" class="wq-muted">{{ t('No jobs yet.') }}</p>
      <div v-else class="flex overflow-x-auto" @pointermove="moveDrag" @pointerup="up">
        <div class="shrink-0 pe-2">
          <div class="h-6" />
          <div v-for="wc in v.work_centers" :key="wc" class="flex h-12 items-center font-medium">{{ wc }}</div>
        </div>
        <div class="relative shrink-0" :style="{ width: width + 'px' }">
          <div class="relative h-6 border-b border-outline-gray-2">
            <span v-for="(d, i) in days" :key="i" class="absolute text-xs text-ink-gray-6" :style="{ left: i * 24 * PX_H + 'px' }">{{ d.toISOString().slice(5, 10) }}</span>
          </div>
          <div v-for="wc in v.work_centers" :key="wc" class="relative h-12 border-b border-outline-gray-1">
            <div v-for="(d, i) in days" :key="i" class="absolute top-0 h-full border-s border-outline-gray-1" :style="{ left: i * 24 * PX_H + 'px' }" />
            <div v-for="o in v.rows[wc].filter((o) => o.start)" :key="o.id"
                 class="absolute top-1 h-10 cursor-grab overflow-hidden rounded px-1 text-xs leading-tight"
                 :class="bad.has(o.id) ? 'bg-surface-red-2 ring-2 ring-red-500' : 'bg-surface-blue-2'"
                 :style="{ left: x(o.start) + (drag?.id === o.id ? drag.dx : 0) + 'px', width: Math.max(8, (o.minutes / 60) * PX_H) + 'px' }"
                 :title="`${o.job_name} ${o.seq}. ${o.operation} · ${hhmm(o.start)}–${hhmm(o.end)}${o.due ? ' · ' + t('due') + ' ' + o.due : ''}`"
                 @pointerdown="down($event, o)">
              <div class="font-medium">{{ o.job_name }}/{{ o.seq }} {{ o.operation }}</div>
              <div v-if="o.pct != null" class="h-1 rounded bg-surface-green-3" :style="{ width: o.pct + '%' }" />
            </div>
          </div>
        </div>
      </div>
    </section>
    <section v-if="v.conflicts.length || unscheduled.length" class="wq-panel mb-5 p-5 text-sm">
      <h2 class="mb-2 font-semibold">{{ t('To look at') }}</h2>
      <ul><li v-for="(c, i) in v.conflicts.filter((c) => c.kind !== 'unscheduled')" :key="i" class="text-ink-red-6">{{ c.text }}</li></ul>
      <div v-for="o in unscheduled" :key="o.id" class="mt-1 flex items-center gap-2"><Badge :label="t('not scheduled')" />{{ o.job_name }}/{{ o.seq }} {{ o.operation }} · {{ o.work_center }} · {{ o.minutes }} min
        <Button v-if="v.can_edit" size="sm" :label="t('Place at the start of the board')" @click="place(o)" /></div>
    </section>
  </template>
</template>
