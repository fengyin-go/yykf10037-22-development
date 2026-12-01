<template>
  <section class="dispatch-check" data-testid="dispatch-check">
    <header class="panel-head">
      <div>
        <h3>发车核验</h3>
        <p class="page-desc">
          确认发车前按车辆实际路线逐段核对复查结果和通行核查联，未获本路段通行资格的车辆不出发。
        </p>
      </div>
      <button class="btn" data-testid="dispatch-refresh" type="button" @click="reload">刷新</button>
    </header>

    <p v-if="message" class="notice" data-testid="dispatch-message">{{ message }}</p>
    <p v-if="errorMessage" class="error-text" data-testid="dispatch-error">{{ errorMessage }}</p>

    <table class="data-table">
      <thead>
        <tr>
          <th>车辆编号</th>
          <th>实际路线</th>
          <th>发车核验</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="vehicle in vehicles"
          :key="vehicle.id"
          :data-testid="`dispatch-row-${vehicle.id}`"
          :data-dispatch="vehicle.status"
        >
          <td>{{ vehicle['车辆编号'] }}</td>
          <td>{{ routeOf(vehicle) || '未填写' }}</td>
          <td>
            <span v-if="checks[vehicle.id]" :class="['badge', checks[vehicle.id].ok ? 'ok' : 'bad']">
              {{ checks[vehicle.id].ok ? '可发车' : '不可发车' }}
            </span>
            <span v-else>未核验</span>
          </td>
          <td class="row-actions">
            <button
              class="link"
              type="button"
              :data-testid="`dispatch-preflight-${vehicle.id}`"
              @click="preflight(vehicle)"
            >
              发车核验
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`dispatch-confirm-${vehicle.id}`"
              :disabled="!checks[vehicle.id]?.ok || vehicle.status === '运输中'"
              @click="dispatch(vehicle)"
            >
              确认发车
            </button>
          </td>
        </tr>
        <tr v-if="!vehicles.length">
          <td colspan="4" class="empty-state">暂无待发车车辆</td>
        </tr>
      </tbody>
    </table>

    <section v-if="activeCheck" class="check-detail" data-testid="dispatch-detail">
      <p :class="activeCheck.ok ? '' : 'error-text'">{{ activeCheck.message }}</p>
      <ul>
        <li
          v-for="check in activeCheck.checks"
          :key="check.路段"
          :data-testid="`dispatch-check-${check.路段}`"
        >
          {{ check['路段'] }}：
          <span :class="check['是否放行'] ? '' : 'error-text'">{{ check['原因'] }}</span>
        </li>
      </ul>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listEntries, preflightDispatch, runAction } from '@/api/backend-service'
import type { DispatchVerification, EntryRow } from '@/data/types'

const vehicles = ref<EntryRow[]>([])
const checks = ref<Record<number, DispatchVerification>>({})
const activeCheck = ref<DispatchVerification | null>(null)
const message = ref('')
const errorMessage = ref('')

const ROUTE_FIELDS = ['通行路线', '实际路线', '需求路段']

function routeOf(vehicle: EntryRow): string {
  for (const field of ROUTE_FIELDS) {
    const value = vehicle[field]
    if (value) return String(value)
  }
  return ''
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries('transport', {})
    vehicles.value = payload.items.filter(
      (item) => item.status === '待确认' || item.status === '草稿',
    )
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交通单读取失败'
  }
}

async function preflight(vehicle: EntryRow) {
  errorMessage.value = ''
  message.value = ''
  try {
    const result = await preflightDispatch(Number(vehicle.id))
    checks.value = { ...checks.value, [Number(vehicle.id)]: result }
    activeCheck.value = result
    message.value = result.message
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '发车核验失败'
  }
}

async function dispatch(vehicle: EntryRow) {
  errorMessage.value = ''
  message.value = ''
  try {
    const result = await runAction('transport', Number(vehicle.id), '确认发车')
    if (!result.ok) throw new Error(result.message)
    message.value = result.message
    const detail = result.detail as { 核验?: DispatchVerification } | undefined
    if (detail?.核验) {
      checks.value = { ...checks.value, [Number(vehicle.id)]: detail.核验 }
      activeCheck.value = detail.核验
    }
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认发车失败'
  }
}

onMounted(reload)

defineExpose({ reload })
</script>
