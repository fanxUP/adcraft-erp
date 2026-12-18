<template>
  <el-button v-if="allowed" text type="primary" size="small" @click="open">财务收支</el-button>
  <el-dialog v-model="visible" append-to-body :title="label + ' · 财务收支'" width="min(950px,96vw)">
    <el-tabs
      ><el-tab-pane label="已入账流水">
        <el-table v-loading="busy" :data="rows">
          <el-table-column prop="entry_date" label="日期" />
          <el-table-column prop="account_label" label="账户" />
          <el-table-column label="来源单号 / 流水 ID" show-overflow-tooltip
            ><template #default="{ row }">{{
              row.source_no || row.source_id || row.id
            }}</template></el-table-column
          >
          <el-table-column label="收支金额"
            ><template #default="{ row }"
              >{{ row.income_amount ? '收入' : '支出' }}
              {{ row.income_amount || row.expense_amount }}</template
            ></el-table-column
          >
          <el-table-column label="归属状态" min-width="180"
            ><template #default="{ row }">{{ description(row) }}</template></el-table-column
          >
          <el-table-column label="来源"
            ><template #default="{ row }"
              ><router-link
                :to="
                  row.source_kind === 'expense'
                    ? { path: '/expenses', query: { expense_id: row.source_id } }
                    : {
                        path: '/bank-ledger',
                        query: { account_id: row.account_id, entry_date: row.entry_date },
                      }
                "
                >{{ row.source_label }}</router-link
              ></template
            ></el-table-column
          >
        </el-table>
        <el-pagination
          v-model:current-page="page"
          :total="total"
          :page-size="50"
          layout="prev,pager,next"
          @current-change="load"
        /> </el-tab-pane
    ></el-tabs>
  </el-dialog>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { get } from '@/api'
import { description } from '@/api/vehicleFinance'
import type { BankLedgerSearchResult } from '@/api/companyAccounts'
const props = defineProps<{ id: string; label: string; employee?: boolean }>()
const auth = useAuthStore()
const allowed = computed(
  () =>
    auth.canAll(['company_account:read', 'company_account:ledger_read', 'expense:read']) &&
    (!props.employee || auth.can('salary:read')),
)
const visible = ref(false),
  busy = ref(false),
  page = ref(1),
  total = ref(0),
  rows = ref<BankLedgerSearchResult['items']>([])
async function load() {
  busy.value = true
  rows.value = []
  try {
    const data = await get<BankLedgerSearchResult>('/finance/vehicle-allocations', {
      params: { [props.employee ? 'person_id' : 'vehicle_id']: props.id, page: page.value },
    })
    total.value = data.total
    rows.value = data.items
  } finally {
    busy.value = false
  }
}
function open() {
  visible.value = true
  page.value = 1
  void load()
}
</script>
