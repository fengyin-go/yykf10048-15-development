<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button
          v-if="meta.key === 'receipt'"
          class="btn primary"
          data-testid="open-batch"
          type="button"
          @click="openBatch"
        >
          批次逐项签收
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'receipt'"
              class="link"
              type="button"
              :data-testid="`recover-${row.id}`"
              @click="recoverBatch(String(row.批次编号))"
            >
              恢复批次
            </button>
            <button
              v-if="meta.key === 'receipt'"
              class="link"
              type="button"
              :data-testid="`evidence-${row.id}`"
              @click="openEvidence(String(row.回执编号))"
            >
              补清理凭据
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showBatch" class="modal-backdrop" data-testid="batch-modal">
      <form class="modal batch-modal" @submit.prevent="submitBatch">
        <h3>批次逐项签收（C1 / C2 / C3…）</h3>
        <p class="page-desc">同批逐项独立核验：单项错误不影响其他租约，重复回执只结案一次。</p>
        <label class="create-field">
          <span>批次编号</span>
          <input v-model="batchNo" data-testid="batch-no" required placeholder="例如 B-20261204-01" />
        </label>
        <div v-for="(item, index) in batchItems" :key="index" class="batch-item">
          <input v-model="item.回执编号" data-testid="batch-item-receipt" placeholder="回执编号" required />
          <input v-model="item.关联租约" data-testid="batch-item-lease" placeholder="关联租约编号" required />
          <input v-model="item.轮次" data-testid="batch-item-round" placeholder="轮次，如 R1" required />
          <button class="btn ghost" type="button" @click="removeBatchItem(index)">移除</button>
        </div>
        <button class="btn" type="button" @click="addBatchItem">追加一项</button>
        <div v-if="batchResults.length" class="batch-results" data-testid="batch-results">
          <p v-for="line in batchResults" :key="line.签收单编号" :class="['batch-result', line.签收结果 === '签收成功' ? 'ok' : 'bad']">
            {{ line.回执编号 }}（{{ line.关联租约 }} / {{ line.轮次 }}）：{{ line.签收结果 }}
            <template v-if="line.结案编号">｜结案编号 {{ line.结案编号 }}</template>
            <template v-if="line.附注">｜{{ line.附注 }}</template>
          </p>
        </div>
        <div class="page-actions">
          <button class="btn" type="button" @click="showBatch = false">关闭</button>
          <button class="btn primary" data-testid="submit-batch" type="submit" :disabled="creating">
            {{ creating ? '核验中…' : '提交批次核验' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showEvidence" class="modal-backdrop" data-testid="evidence-modal">
      <form class="modal" @submit.prevent="submitEvidence">
        <h3>补交清理凭据</h3>
        <p class="page-desc">在原批次、原签收关联上继续核验，不新建关联、不改结案编号。</p>
        <label class="create-field">
          <span>回执编号</span>
          <input v-model="evidenceReceiptNo" data-testid="evidence-receipt-no" required placeholder="已签收的回执编号" />
        </label>
        <label class="create-field">
          <span>实际清理凭据</span>
          <input v-model="evidenceText" data-testid="evidence-text" required placeholder="例如：已删除本地结果目录并清空重试缓存" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showEvidence = false">取消</button>
          <button class="btn primary" data-testid="submit-evidence" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '归档凭据' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  recoverReceiptBatch,
  runAction as applyAction,
  submitReceiptBatch,
  submitReceiptEvidence,
} from '@/api/backend-service'
import type { EntryRow, ReceiptItemInput } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => {
  if (meta.key === 'receipt') {
    return [
      { label: meta.metrics[0], value: total.value },
      { label: meta.metrics[1], value: rows.value.filter((row) => row.status === '已拒收').length },
      {
        label: meta.metrics[2],
        value: rows.value.filter((row) => row.status === '已签收' || row.status === '已补凭据').length,
      },
    ]
  }
  return [
    { label: meta.metrics[0], value: total.value },
    { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
    {
      label: meta.metrics[2],
      value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
    },
  ]
})
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

const showBatch = ref(false)
const batchNo = ref('')
const batchItems = ref<ReceiptItemInput[]>([emptyBatchItem()])
const batchResults = ref<{ 回执编号: string; 关联租约: string; 轮次: string; 签收结果: string; 签收单编号: string; 结案编号: string; 附注: string }[]>([])
const showEvidence = ref(false)
const evidenceReceiptNo = ref('')
const evidenceText = ref('')

function emptyBatchItem(): ReceiptItemInput {
  return { 回执编号: '', 关联租约: '', 轮次: '' }
}

function openBatch() {
  batchNo.value = ''
  batchItems.value = [emptyBatchItem()]
  batchResults.value = []
  errorMessage.value = ''
  showBatch.value = true
}

function addBatchItem() {
  batchItems.value.push(emptyBatchItem())
}

function removeBatchItem(index: number) {
  batchItems.value.splice(index, 1)
}

async function submitBatch() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await submitReceiptBatch(batchNo.value, batchItems.value)
    if (!result.ok) throw new Error(result.message)
    batchResults.value = result.items
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次签收失败'
  } finally {
    creating.value = false
  }
}

async function recoverBatch(no: string) {
  errorMessage.value = ''
  try {
    const result = await recoverReceiptBatch(no)
    if (!result.ok) throw new Error(result.message)
    errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次恢复失败'
  }
}

function openEvidence(receiptNo: string) {
  evidenceReceiptNo.value = receiptNo
  evidenceText.value = ''
  errorMessage.value = ''
  showEvidence.value = true
}

async function submitEvidence() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await submitReceiptEvidence(evidenceReceiptNo.value, evidenceText.value)
    if (!result.ok) throw new Error(result.message)
    showEvidence.value = false
    errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '凭据补录失败'
  } finally {
    creating.value = false
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
