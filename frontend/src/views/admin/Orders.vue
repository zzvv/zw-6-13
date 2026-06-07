<template>
  <div>
    <h2>订单管理</h2>
    <el-table :data="orders" border>
      <el-table-column prop="order_no" label="订单号" width="180" />
      <el-table-column prop="status" label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="address" label="地址" />
      <el-table-column prop="service_date" label="服务时间" width="160" />
      <el-table-column prop="customer_id" label="客户ID" width="80" />
      <el-table-column prop="worker_id" label="工人ID" width="80" />
      <el-table-column label="操作" width="160">
        <template #default="{ row }">
          <el-button v-if="row.status === 'pending'" size="small" type="primary" @click="openAssign(row)">分配</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="分配工人" width="520px" @open="loadWorkerAvailability">
      <el-form label-width="80px">
        <el-form-item label="选择工人">
          <el-select v-model="workerId" placeholder="选择工人" style="width: 100%" @change="onWorkerSelect">
            <el-option
              v-for="w in workerAvailability"
              :key="w.worker_id"
              :label="buildWorkerLabel(w)"
              :value="w.worker_id"
              :disabled="w.has_conflict"
            >
              <div style="display: flex; justify-content: space-between; align-items: center; width: 100%">
                <span>{{ w.worker_name }} (ID: {{ w.worker_id }})</span>
                <el-tag
                  v-if="w.has_conflict"
                  type="danger"
                  size="small"
                  effect="light"
                >
                  时间冲突
                </el-tag>
                <el-tag v-else type="success" size="small" effect="light">
                  可分配
                </el-tag>
              </div>
            </el-option>
          </el-select>
        </el-form-item>

        <el-form-item v-if="selectedWorkerInfo" label="排班状态">
          <el-alert
            :title="selectedWorkerInfo.message"
            :type="selectedWorkerInfo.has_conflict ? 'error' : 'success'"
            :closable="false"
            show-icon
          />
        </el-form-item>

        <el-form-item v-if="selectedWorkerInfo && selectedWorkerInfo.schedules.length > 0" label="当日排班">
          <div style="width: 100%">
            <el-table :data="selectedWorkerInfo.schedules" size="small" border>
              <el-table-column prop="start_time" label="开始时间" width="100" />
              <el-table-column prop="end_time" label="结束时间" width="100" />
              <el-table-column label="状态" width="80">
                <template #default="{ row }">
                  <el-tag :type="row.is_available ? 'success' : 'danger'" size="small">
                    {{ row.is_available ? '可约' : '休息' }}
                  </el-tag>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-form-item>

        <el-form-item v-if="selectedWorkerInfo && selectedWorkerInfo.conflicting_orders.length > 0" label="冲突订单">
          <div style="width: 100%">
            <el-table :data="selectedWorkerInfo.conflicting_orders" size="small" border>
              <el-table-column prop="order_no" label="订单号" width="160" />
              <el-table-column prop="service_date" label="服务时间" />
              <el-table-column prop="status" label="状态" width="80">
                <template #default="{ row }">
                  <el-tag size="small">{{ statusLabel(row.status) }}</el-tag>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          @click="submitAssign"
          :disabled="!workerId || (selectedWorkerInfo && selectedWorkerInfo.has_conflict)"
        >
          确认
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import request from '../../api/request'
import { ElMessage } from 'element-plus'

const orders = ref([])
const workers = ref([])
const dialogVisible = ref(false)
const currentOrder = ref(null)
const workerId = ref(null)
const workerAvailability = ref([])

onMounted(async () => {
  orders.value = await request.get('/admin/orders')
  workers.value = await request.get('/admin/users?role=worker')
})

const selectedWorkerInfo = computed(() => {
  if (!workerId.value) return null
  return workerAvailability.value.find(w => w.worker_id === workerId.value) || null
})

function statusType(s) {
  const map = { pending: 'warning', assigned: 'info', accepted: 'primary', in_service: '', completed: 'success', cancelled: 'danger' }
  return map[s] || 'info'
}
function statusLabel(s) {
  const map = { pending: '待分配', assigned: '已分配', accepted: '已接受', in_service: '服务中', completed: '已完成', cancelled: '已取消' }
  return map[s] || s
}

function buildWorkerLabel(w) {
  const status = w.has_conflict ? '【时间冲突】' : '【可分配】'
  return `${status} ${w.worker_name} (ID: ${w.worker_id})`
}

function onWorkerSelect() {
}

async function openAssign(row) {
  currentOrder.value = row
  workerId.value = null
  workerAvailability.value = []
  dialogVisible.value = true
}

async function loadWorkerAvailability() {
  if (!currentOrder.value) return
  try {
    workerAvailability.value = await request.get('/admin/orders/' + currentOrder.value.id + '/worker-availability')
  } catch (e) {
    workerAvailability.value = []
  }
}

async function submitAssign() {
  if (selectedWorkerInfo.value && selectedWorkerInfo.value.has_conflict) {
    ElMessage.error(selectedWorkerInfo.value.message)
    return
  }
  await request.post('/admin/orders/' + currentOrder.value.id + '/assign?worker_id=' + workerId.value)
  ElMessage.success('分配成功')
  dialogVisible.value = false
  orders.value = await request.get('/admin/orders')
}
</script>
