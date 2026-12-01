<template>
  <section class="segment-review" data-testid="segment-review">
    <header class="panel-head">
      <div>
        <h3>路段整组复查</h3>
        <p class="page-desc">勾选同一组路段一起复查，批量确认后按路段签发通行核查联。</p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="segment-refresh" type="button" @click="reload">刷新</button>
        <button
          class="btn primary"
          data-testid="segment-open-batch"
          type="button"
          :disabled="!selectedIds.length || busy"
          @click="openSelected"
        >
          发起复查（{{ selectedIds.length }} 段）
        </button>
      </div>
    </header>

    <p v-if="message" class="notice" data-testid="segment-message">{{ message }}</p>
    <p v-if="errorMessage" class="error-text" data-testid="segment-error">{{ errorMessage }}</p>

    <table class="data-table segment-table">
      <thead>
        <tr>
          <th>选择</th>
          <th>所属线路</th>
          <th>路段</th>
          <th>现场结果</th>
          <th>复查结果</th>
          <th>核查联</th>
          <th>当前状态</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="segment in segments"
          :key="segment.id"
          :data-testid="`segment-row-${segment.id}`"
          :data-review="segment.复查结果 || '待复查'"
        >
          <td>
            <input
              v-model="selectedIds"
              type="checkbox"
              :value="segment.id"
              :data-testid="`segment-select-${segment.id}`"
            />
          </td>
          <td>{{ segment.所属线路 || '—' }}</td>
          <td>{{ segment.路段 }}</td>
          <td>{{ segment.现场结果 || '—' }}</td>
          <td>
            <span :class="['badge', segment.复查结果 === '通行' ? 'ok' : segment.复查结果 === '整改' ? 'bad' : '']">
              {{ segment.复查结果 || '待复查' }}
            </span>
          </td>
          <td>{{ segment.通行核查联 || '—' }}</td>
          <td>{{ segment.status }}</td>
        </tr>
        <tr v-if="!segments.length">
          <td colspan="7" class="empty-state">暂无带路段信息的巡逻记录</td>
        </tr>
      </tbody>
    </table>

    <section v-if="batch" class="batch-panel" data-testid="segment-batch">
      <header class="batch-head">
        <strong>批次 {{ batch.batch_no }}</strong>
        <span :class="['badge', batch.status === '已办结' ? 'ok' : '']">{{ batch.status }}</span>
      </header>
      <form class="batch-results" @submit.prevent="confirmAll">
        <div
          v-for="(seg, index) in batch.segments"
          :key="seg.patrol_id"
          class="batch-row"
          :data-testid="`batch-segment-${seg.patrol_id}`"
        >
          <span class="batch-segment-name">{{ seg.路段 }}</span>
          <label>
            现场结果
            <input
              v-model="draft[seg.patrol_id].scene"
              :data-testid="`batch-scene-${seg.patrol_id}`"
              placeholder="如：路障已清除 / 边坡塌方"
            />
          </label>
          <label>
            复查结果
            <select v-model="draft[seg.patrol_id].result" :data-testid="`batch-result-${seg.patrol_id}`">
              <option value="">待定（按现场推断）</option>
              <option value="通行">通行</option>
              <option value="整改">整改</option>
            </select>
          </label>
          <span class="batch-cert">{{ seg.核查联号 || '—' }}</span>
          <button
            class="link"
            type="button"
            :data-testid="`batch-followup-${seg.patrol_id}`"
            @click="followUp(index)"
          >
            逐条登记
          </button>
        </div>
        <div class="page-actions">
          <button class="btn primary" data-testid="batch-confirm" type="submit" :disabled="busy">
            批量确认复查
          </button>
        </div>
      </form>
      <ul class="cert-list">
        <li v-for="cert in batchCerts" :key="cert.cert_no" :data-testid="`cert-${cert.cert_no}`">
          {{ cert.cert_no }} · {{ cert.路段 }} ·
          {{ cert.是否原件 ? '原件' : '车辆联' }} · {{ cert.status }}
          <span v-if="cert.consumed_by">（{{ cert.consumed_by }} 已领取）</span>
        </li>
      </ul>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  confirmBatch,
  listBatches,
  listClearances,
  listSegments,
  openBatch,
  reviewSegment,
} from '@/api/backend-service'
import type { ClearanceCertificate, ReviewBatch, SegmentRow } from '@/data/types'

const segments = ref<SegmentRow[]>([])
const selectedIds = ref<number[]>([])
const batch = ref<ReviewBatch | null>(null)
const certs = ref<ClearanceCertificate[]>([])
const message = ref('')
const errorMessage = ref('')
const busy = ref(false)
const draft = reactive<Record<number, { scene: string; result: string }>>({})

const batchCerts = computed(() => {
  if (!batch.value) return certs.value
  const inBatch = new Set(batch.value.segments.map((seg) => seg.路段))
  return certs.value.filter((cert) => inBatch.has(cert.路段))
})

function syncDraft(next: ReviewBatch) {
  for (const seg of next.segments) {
    const previous = draft[seg.patrol_id]
    draft[seg.patrol_id] = {
      scene: previous?.scene || seg.现场结果 || '',
      result: previous?.result || seg.复查结果 || '',
    }
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    segments.value = await listSegments()
    certs.value = await listClearances()
    // 重新进入列表时，自动接上这些路段已有的复查批次：回包中断/离开页面后
    // 再回来，仍然是原来那组路段，甲段已签发的核查联不会重开。
    const batches = await listBatches()
    const ids = new Set(segments.value.map((segment) => Number(segment.id)))
    const relevant = batches.find((item) => item.segment_ids.every((id) => ids.has(id)))
    if (!batch.value && relevant) {
      batch.value = relevant
      syncDraft(relevant)
    } else if (batch.value) {
      const refreshed = batches.find((item) => item.batch_no === batch.value?.batch_no)
      if (refreshed) batch.value = refreshed
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '路段列表读取失败'
  }
}

async function openSelected() {
  busy.value = true
  errorMessage.value = ''
  message.value = ''
  try {
    const opened = await openBatch([...selectedIds.value].sort((a, b) => a - b))
    batch.value = opened
    syncDraft(opened)
    message.value = `已打开复查批次 ${opened.batch_no}，共 ${opened.segments.length} 段`
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '打开复查批次失败'
  } finally {
    busy.value = false
  }
}

async function submitResults(
  results: Array<{ patrol_id: number; 现场结果?: string; 复查结果?: string; 复查结论?: string }>,
) {
  if (!batch.value) return
  busy.value = true
  errorMessage.value = ''
  message.value = ''
  try {
    const updated = await confirmBatch(batch.value.batch_no, results)
    batch.value = updated
    syncDraft(updated)
    certs.value = await listClearances()
    segments.value = await listSegments()
    message.value = `批次 ${updated.batch_no} 已${updated.status}`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量确认复查失败'
  } finally {
    busy.value = false
  }
}

async function confirmAll() {
  if (!batch.value) return
  const results = batch.value.segments.map((seg) => ({
    patrol_id: seg.patrol_id,
    现场结果: draft[seg.patrol_id]?.scene || seg.现场结果,
    复查结果: draft[seg.patrol_id]?.result || seg.复查结果,
  }))
  await submitResults(results)
}

async function followUp(index: number) {
  if (!batch.value) return
  const seg = batch.value.segments[index]
  const result = draft[seg.patrol_id]?.result
  if (!result) {
    errorMessage.value = `请先为${seg.路段}选择通行或整改`
    return
  }
  busy.value = true
  errorMessage.value = ''
  try {
    const updated = await reviewSegment(
      seg.patrol_id,
      result,
      draft[seg.patrol_id]?.scene || seg.现场结果,
    )
    batch.value = updated
    syncDraft(updated)
    certs.value = await listClearances()
    segments.value = await listSegments()
    message.value = `${seg.路段} 已登记为${result}`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记复查结果失败'
  } finally {
    busy.value = false
  }
}

onMounted(reload)

defineExpose({ reload })
</script>
