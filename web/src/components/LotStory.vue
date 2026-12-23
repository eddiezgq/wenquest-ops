<script setup>
// Everything the records say about one lot sold as it was bought (ADR-0064), in order of time.
import { Badge, Button } from 'frappe-ui'
import { t } from '../i18n'
defineProps({ s: { type: Object, required: true }, canRecall: { type: Boolean, default: false } })
defineEmits(['recall'])
const KIND = { inspected: ['Inspected', 'lucide-scan-search', 'text-ink-gray-7'], nonconformance: ['Nonconformance', 'lucide-triangle-alert', 'text-ink-amber-8'], retained: ['Samples retained', 'lucide-archive', 'text-ink-gray-7'],
  scrapped: ['Scrapped', 'lucide-trash-2', 'text-ink-gray-7'], sent: ['Sent to customers', 'lucide-truck', 'text-ink-gray-7'], complaint: ['Complaint', 'lucide-message-square-warning', 'text-ink-red-7'], recall: ['Recall', 'lucide-siren', 'text-ink-red-7'] }
const RES = { released: 'green', rejected: 'red', judged: 'amber', in_progress: 'gray' }
</script>

<template>
  <header class="mb-5 flex flex-wrap items-start justify-between gap-3">
    <div><h2 class="text-xl font-semibold text-ink-gray-9">{{ s.start.item_code ? t('{item} lot {lot}', { item: s.start.item_code, lot: s.start.lot_no }) : t('Lot {lot}', { lot: s.start.lot_no }) }}</h2>
      <p class="mt-1 max-w-4xl text-base text-ink-gray-7">{{ [s.suppliers.join(', '), t('items: {list}', { list: s.items.join(', ') })].filter(Boolean).join(' · ') }}</p></div>
    <Button v-if="canRecall" data-help="lot-recall" icon-left="lucide-siren" :label="t('Start a recall of these lots')" @click="$emit('recall')" />
  </header>
  <ol data-help="lot-events" class="mb-6 max-w-4xl"><li v-for="e in s.events" :key="e.on + e.kind" class="relative grid grid-cols-[6.5rem_1.5rem_1fr] gap-3 pb-5 text-base">
    <span class="text-ink-gray-7">{{ e.on || t('no date') }}</span><span class="line flex justify-center"><span class="z-10 h-6 bg-surface-base pt-0.5" aria-hidden="true"><span :class="[KIND[e.kind][1], KIND[e.kind][2]]" class="block size-5" /></span></span>
    <div><p class="font-medium text-ink-gray-9">{{ t(KIND[e.kind][0]) }}<span v-if="e.count > 1" class="font-normal text-ink-gray-7"> ({{ e.count }})</span></p>
      <ul class="text-ink-gray-8"><li v-for="l in e.lines" :key="l.text"><RouterLink v-if="l.link" :to="l.link" class="hover:underline">{{ l.text }}</RouterLink><span v-else>{{ l.text }}</span></li></ul>
      <p v-if="e.count > e.lines.length" class="text-sm text-ink-gray-6">{{ t('and {n} more', { n: e.count - e.lines.length }) }}</p></div></li></ol>

  <section v-if="s.inspections.length" class="mb-6"><h3 class="wq-h2">{{ t('Incoming inspections') }}</h3>
    <div class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Item') }}</th><th>{{ t('Inspection') }}</th><th>{{ t('Date') }}</th><th>{{ t('Purchase order') }}</th><th>{{ t('Made, expires') }}</th><th class="text-right">{{ t('With a defect') }}</th><th>{{ t('Result') }}</th><th>{{ t('Nonconformance') }}</th></tr></thead>
      <tbody><tr v-for="(i, n) in s.inspections" :key="n"><td class="font-medium">{{ i.item }}</td><td><RouterLink v-if="i.id" :to="i.link" class="wq-link">{{ i.name }}</RouterLink><span v-else>{{ i.name }}</span></td><td>{{ i.on }}</td><td>{{ i.po }}</td><td>{{ [i.made_on, i.expires_on].filter(Boolean).join(' – ') }}</td><td class="text-right">{{ i.defective ?? '–' }} / {{ i.sample ?? '–' }}</td>
        <td><Badge v-if="i.result" :theme="RES[i.result]" :label="t(i.result.replace('_', ' '))" /></td><td><RouterLink v-if="i.ncr_id" :to="`/quality/ncr/${i.ncr_id}`" class="wq-link">{{ i.ncr }}</RouterLink><span v-else>{{ i.ncr }}</span></td></tr></tbody></table></div></section>

  <section data-help="lot-sent" class="mb-6"><h3 class="wq-h2">{{ t('Who received it') }}</h3>
    <p v-if="s.customers.length" class="mb-2 text-base text-ink-gray-8">{{ t('{n} customers: {list}', { n: s.customers.length, list: s.customers.join(', ') }) }}</p>
    <p v-if="s.item_only" class="mb-2 text-base text-ink-amber-8">{{ t('{n} deliveries name the item but no lot: they may hold it.', { n: s.item_only }) }}</p>
    <div v-if="s.shipments.length" class="max-h-96 overflow-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Date') }}</th><th>{{ t('Customer') }}</th><th>{{ t('Item') }}</th><th class="text-right">{{ t('Quantity') }}</th><th>{{ t('Document number') }}</th><th>{{ t('Matched by') }}</th></tr></thead>
      <tbody><tr v-for="x in s.shipments" :key="`${x.delivery_note}:${x.line}:${x.item_code}`"><td>{{ x.posting_date }}</td><td>{{ x.customer_name || x.customer }}</td><td>{{ x.item_code }}</td><td class="text-right">{{ x.qty }}</td><td>{{ x.delivery_note }}</td><td><Badge :theme="x.batch_match === 'batch' ? 'green' : 'amber'" :label="x.batch_match === 'bundle' ? t('batch in an ERPNext bundle') : t(x.batch_match)" /></td></tr></tbody></table></div>
    <p v-else class="wq-muted">{{ s.sent_until ? t('No delivery found. The list of goods sent ends on {date}.', { date: s.sent_until }) : t('No deliveries are recorded. Bring in the list of goods sent from your ERP to see who received a lot.') }}</p></section>
</template>

<style scoped>
.line { position: relative; }
li:not(:last-child) > .line::after { content: ''; position: absolute; top: 1.25rem; bottom: -1.25rem; width: 1px; background: #cfd6dc; }
</style>
