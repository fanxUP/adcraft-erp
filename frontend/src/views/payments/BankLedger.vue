<template>
  <AppPage>
    <template #header>
      <PageHeader title="银行台账" description="按银行、微信、支付宝、现金和其他账户查看收支流水与账面余额。" />
    </template>

    <el-tabs v-model="activeSection" aria-label="银行台账分类" class="bank-ledger-sections">
      <el-tab-pane v-if="canReadAccounts" label="账户流水" name="accounts" />
      <el-tab-pane v-if="canReadPayments" label="付款记录" name="payments" />
      <el-tab-pane v-if="canReadPayments" label="待归户付款" name="unassigned" />
      <el-tab-pane v-if="canReadPayments" label="日期待核实" name="undated" />
    </el-tabs>

    <template v-if="activeSection === 'accounts'">

    <StatePanel v-if="accountsLoading" state="loading" title="正在加载账户" />
    <StatePanel
      v-else-if="accountsError"
      state="error"
      title="账户加载失败"
      action-label="重试"
      @action="loadAccounts"
    />
    <StatePanel v-else-if="!accounts.length" title="暂无可用账户" description="请先在公司账户中登记银行、微信、支付宝、现金或其他账户。">
      <template #actions>
        <router-link :to="{ name: 'CompanyAccountList' }">查看公司账户</router-link>
      </template>
    </StatePanel>

    <template v-else>
    <el-form class="bank-ledger-search" @submit.prevent="applyLedgerSearch">
      <OwnershipFilters v-model="ownershipFilters" />
      <el-button @click="exportLedger">导出已筛选流水</el-button><VehicleReconciliation />
      <VehicleMatches />
      <div class="bank-ledger-search-scope">搜索范围：<strong>{{ searchScopeLabel }}</strong></div>
      <div class="bank-ledger-search-row">
        <el-form-item label="关键词">
          <el-input
            v-model="searchDraft.keyword"
            maxlength="120"
            clearable
            :placeholder="isAllAccountsScope ? '账户、对方户名、摘要、备注、分类、项目或部门' : '对方户名、摘要、备注、分类、项目或部门'"
            @keyup.enter="applyLedgerSearch"
          />
        </el-form-item>
        <el-form-item label="日期范围">
          <el-date-picker
            v-model="searchDraft.date_range"
            type="daterange"
            value-format="YYYY-MM-DD"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            clearable
          />
        </el-form-item>
        <el-form-item v-if="isAllAccountsScope" label="账户">
          <el-select v-model="searchDraft.account_id" clearable filterable placeholder="全部账户">
            <el-option v-for="account in accounts" :key="account.id" :label="accountTabLabel(account) + (account.is_active ? '' : '（已停用）')" :value="account.id" />
          </el-select>
        </el-form-item>
      </div>
      <div class="bank-ledger-search-row bank-ledger-search-advanced">
        <el-form-item label="收支方向">
          <el-select v-model="searchDraft.direction" clearable placeholder="全部方向">
            <el-option label="收入" value="income" />
            <el-option label="支出" value="expense" />
          </el-select>
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="searchDraft.category" clearable filterable placeholder="全部分类">
            <el-option v-for="category in searchCategoryOptions" :key="category" :label="category" :value="category" />
          </el-select>
        </el-form-item>
        <el-form-item label="金额范围">
          <div class="bank-ledger-amount-range">
            <el-input-number v-model="searchDraft.amount_min" :min="0" :precision="2" :step="100" controls-position="right" placeholder="最低金额" aria-label="最低金额" />
            <span>至</span>
            <el-input-number v-model="searchDraft.amount_max" :min="0" :precision="2" :step="100" controls-position="right" placeholder="最高金额" aria-label="最高金额" />
          </div>
        </el-form-item>
        <div class="bank-ledger-search-buttons">
          <el-button type="primary" native-type="submit" :loading="loading">搜索</el-button>
          <el-button :disabled="loading" @click="clearLedgerSearch">清空</el-button>
        </div>
      </div>
    </el-form>

    <el-tabs :model-value="activeAccountId" class="bank-account-tabs" aria-label="资金账户" @update:model-value="selectAccount">
      <el-tab-pane :name="ALL_ACCOUNTS_SCOPE" label="全部账户" lazy>
        <template v-if="isAllAccountsScope">
          <dl class="bank-ledger-summary bank-ledger-result-summary" aria-label="全部账户搜索结果统计" :aria-busy="loading">
            <div><dt>匹配流水</dt><dd>{{ allResult?.summary.matching_count ?? '—' }} 条</dd></div>
            <div><dt>匹配收入</dt><dd>{{ allResult ? formatMoney(allResult.summary.income_amount) : '—' }}</dd></div>
            <div><dt>匹配支出</dt><dd>{{ allResult ? formatMoney(allResult.summary.expense_amount) : '—' }}</dd></div>
            <div><dt>涉及账户</dt><dd>{{ allResult ? `${allResult.summary.account_count} 个` : '—' }}</dd></div>
          </dl>
          <p class="bank-ledger-note">每行余额属于该行账户；不同账户的余额分别计算，不合并为一个余额。</p>
          <DataTableShell aria-label="全部账户流水搜索结果">
            <el-table class="bank-ledger-table" :data="allResult?.items ?? []" row-key="id" stripe>
              <el-table-column label="账户" min-width="190" show-overflow-tooltip>
                <template #default="{ row }">
                  {{ row.account_label }}
                  <el-tag v-if="!row.account_is_active" class="bank-account-status" type="info" size="small">已停用</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="entry_date" label="日期" width="115" />
              <el-table-column label="对方户名" min-width="145" show-overflow-tooltip>
                <template #default="{ row }">{{ row.counterparty_name || '—' }}</template>
              </el-table-column>
              <el-table-column label="车辆及人员归属" min-width="205" show-overflow-tooltip><template #default="{row}">{{row.link_state ? description(row) : ''}}</template></el-table-column>
              <el-table-column prop="category" label="分类" min-width="110" show-overflow-tooltip>
                <template #default="{ row }">{{ row.category || '—' }}</template>
              </el-table-column>
              <el-table-column label="摘要" min-width="160" show-overflow-tooltip>
                <template #default="{ row }">{{ ledgerSummary(row) }}</template>
              </el-table-column>
              <el-table-column label="收入金额" min-width="115" align="right">
                <template #default="{ row }">{{ row.income_amount ? formatMoney(row.income_amount) : '—' }}</template>
              </el-table-column>
              <el-table-column label="支出金额" min-width="115" align="right">
                <template #default="{ row }">{{ row.expense_amount ? formatMoney(row.expense_amount) : '—' }}</template>
              </el-table-column>
              <el-table-column label="余额" min-width="125" align="right">
                <template #default="{ row }">{{ money(row.balance, '—') }}</template>
              </el-table-column>
              <el-table-column label="项目" min-width="150" show-overflow-tooltip>
                <template #default="{ row }">{{ row.project_name || '—' }}</template>
              </el-table-column>
              <el-table-column label="部门/科室" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ row.department || '—' }}</template>
              </el-table-column>
              <el-table-column label="备注" min-width="110">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.entry_type === 'opening_balance' ? 'info' : row.entry_type === 'manual' ? 'warning' : 'success'">{{ row.source_label }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="280" fixed="right">
                <template #default="{ row }">
                  <div class="ledger-row-actions">
                    <el-button text type="primary" @click="showAccountLedger(row.account_id)">查看账户</el-button>
                    <el-button
                      v-if="canClaimSalary && row.entry_type === 'manual' && row.category === '员工工资' && row.expense_amount > 0"
                      text type="primary" @click="openSalaryClaim(row.id)"
                    >认领工资</el-button>
                    <el-button
                      v-if="canMatchAerialReceipt && row.entry_type === 'manual' && row.income_amount > 0"
                      text type="warning" @click="openAerialReceiptMatch(row.id)"
                    >匹配高空作业</el-button>
                    <el-button v-if="canOpenCashSource(row)" text type="primary" @click="openCashSource(row)">查看来源</el-button>
                    <el-button v-if="row.receipt_linked && canReadBankReceipt" text type="primary" @click="openReceivables(row.id)">查看应收</el-button>
                    <el-button v-if="row.receipt_linked && canUnlinkBankReceipt" text type="danger" :disabled="mutating" @click="cancelReceiptAssociation(row.id)">取消关联</el-button>
                  </div>
                </template>
              </el-table-column>
              <template #empty>
                <StatePanel v-if="loading" state="loading" title="正在搜索账户流水" />
                <StatePanel v-else-if="loadError" state="error" title="账户流水搜索失败" action-label="重试" @action="loadLedger" />
                <StatePanel
                  v-else-if="hasActiveSearch"
                  title="没有找到匹配流水"
                  description="尝试缩短关键词，或清除部分筛选条件。"
                  action-label="清空筛选"
                  @action="clearLedgerSearch"
                />
                <StatePanel v-else title="暂无账户流水" description="当前可查看账户还没有台账流水。" />
              </template>
            </el-table>
            <template v-if="allResult && allResult.total > pageSize" #footer>
              <el-pagination v-model:current-page="page" :page-size="pageSize" :total="allResult.total" :pager-count="5" layout="prev, pager, next" />
            </template>
          </DataTableShell>
        </template>
      </el-tab-pane>

      <el-tab-pane v-for="account in accounts" :key="account.id" :name="account.id" lazy>
        <template #label>
          <span class="bank-account-label" :title="accountTabLabel(account)">{{ accountTabLabel(account) }}</span>
          <el-tag v-if="!account.is_active" class="bank-account-status" type="info" size="small">已停用</el-tag>
        </template>

        <template v-if="account.id === activeAccountId">
          <div class="bank-ledger-actions">
            <p class="bank-ledger-hint">
              期初日期及之后，归属此账户的业务收款、付款及手工流水参与余额计算。
            </p>
            <div class="bank-ledger-buttons">
              <el-button v-if="canSetOpeningBalance" :disabled="loading || !result" @click="openOpeningBalance(account)">期初余额</el-button>
              <el-button
                v-if="auth.can('expense:create')"
                :disabled="loading || !result?.opening_balance || !account.is_active"
                @click="openExpenseCreate(account)"
              >登记费用付款</el-button>
              <el-tooltip
                v-if="canCreateEntry && (!result?.opening_balance || !account.is_active)"
                :content="!account.is_active ? '停用账户不能登记新流水' : '请先设置期初余额后登记流水'"
                placement="top"
              >
                <span><el-button type="primary" disabled>登记台账</el-button></span>
              </el-tooltip>
              <el-button
                v-else-if="canCreateEntry"
                type="primary"
                @click="openEntry(account)"
              >登记台账</el-button>
            </div>
          </div>

          <dl class="bank-ledger-summary" aria-label="账户统计" :aria-busy="loading">
            <div><dt>期初余额</dt><dd>{{ result ? money(result.summary.opening_balance, '未设置') : '—' }}</dd></div>
            <div><dt>收入合计</dt><dd>{{ result ? formatMoney(result.summary.income_amount) : '—' }}</dd></div>
            <div><dt>支出合计</dt><dd>{{ result ? formatMoney(result.summary.expense_amount) : '—' }}</dd></div>
            <div><dt>账户余额</dt><dd>{{ result ? money(result.summary.balance, '未建账') : '—' }}</dd></div>
          </dl>
          <dl v-if="hasActiveSearch && result?.matched_summary" class="bank-ledger-summary bank-ledger-result-summary" aria-label="筛选结果统计">
            <div><dt>匹配流水</dt><dd>{{ result.matched_summary.matching_count }} 条</dd></div>
            <div><dt>匹配收入</dt><dd>{{ formatMoney(result.matched_summary.income_amount) }}</dd></div>
            <div><dt>匹配支出</dt><dd>{{ formatMoney(result.matched_summary.expense_amount) }}</dd></div>
            <div><dt>账户统计</dt><dd>仍为全部流水</dd></div>
          </dl>

          <DataTableShell aria-label="账户流水">
            <el-table class="bank-ledger-table" :data="result?.items ?? []" row-key="id" stripe :row-class-name="ledgerRowClassName">
              <el-table-column label="日期" width="115">
                <template #default="{ row }">{{ row.entry_type === 'yearly_total' ? row.year_label : row.entry_type === 'monthly_total' ? row.month_label : row.entry_date }}</template>
              </el-table-column>
              <el-table-column label="对方户名" min-width="145" show-overflow-tooltip>
                <template #default="{ row }">{{ isLedgerSummaryRow(row) ? '' : row.counterparty_name || '—' }}</template>
              </el-table-column>
              <el-table-column label="车辆及人员归属" min-width="205" show-overflow-tooltip><template #default="{row}">{{row.link_state ? description(row) : ''}}</template></el-table-column>
              <el-table-column prop="category" label="分类" min-width="110" show-overflow-tooltip>
                <template #default="{ row }">{{ isLedgerSummaryRow(row) ? '' : row.category || '—' }}</template>
              </el-table-column>
              <el-table-column label="摘要" min-width="160" show-overflow-tooltip>
                <template #default="{ row }">{{ row.entry_type === 'yearly_total' ? '本年合计' : row.entry_type === 'monthly_total' ? '本月合计' : ledgerSummary(row) }}</template>
              </el-table-column>
              <el-table-column label="收入金额" min-width="115" align="right">
                <template #default="{ row }">{{ isLedgerSummaryRow(row) || row.income_amount ? formatMoney(row.income_amount) : '—' }}</template>
              </el-table-column>
              <el-table-column label="支出金额" min-width="115" align="right">
                <template #default="{ row }">{{ isLedgerSummaryRow(row) || row.expense_amount ? formatMoney(row.expense_amount) : '—' }}</template>
              </el-table-column>
              <el-table-column label="余额" min-width="125" align="right">
                <template #default="{ row }">{{ money(row.balance, '—') }}</template>
              </el-table-column>
              <el-table-column label="项目" min-width="150" show-overflow-tooltip>
                <template #default="{ row }">{{ isLedgerSummaryRow(row) ? '' : row.project_name || '—' }}</template>
              </el-table-column>
              <el-table-column label="部门/科室" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ isLedgerSummaryRow(row) ? '' : row.department || '—' }}</template>
              </el-table-column>
              <el-table-column label="备注" min-width="135">
                <template #default="{ row }">
                  <el-tag v-if="!isLedgerSummaryRow(row)" size="small" :type="row.entry_type === 'opening_balance' ? 'info' : row.entry_type === 'manual' ? 'warning' : 'success'">
                    {{ row.source_label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="205" fixed="right">
                <template #default="{ row }">
                  <div v-if="row.entry_type === 'manual'" class="ledger-row-actions">
                    <el-button
                      v-if="canClaimSalary && row.category === '员工工资' && row.expense_amount > 0"
                      text type="primary" :disabled="mutating" @click="openSalaryClaim(row.id)"
                    >认领工资</el-button>
                    <el-button
                      v-if="canMatchAerialReceipt && row.income_amount > 0"
                      text type="warning" :disabled="mutating" @click="openAerialReceiptMatch(row.id)"
                    >匹配高空作业</el-button>
                    <el-button v-if="row.income_amount > 0 && row.category === MAIN_BUSINESS_INCOME && canReadBankReceipt" text type="primary" @click="openReceivables(row.id)">
                      {{ row.receipt_linked ? '查看应收' : '去关联' }}
                    </el-button>
                    <el-button v-if="row.receipt_linked && canUnlinkBankReceipt" text type="danger" :disabled="mutating" @click="cancelReceiptAssociation(row.id)">取消关联</el-button>
                    <template v-if="canCreateEntry && !row.receipt_linked">
                      <el-button text type="primary" :disabled="mutating" @click="openEditEntry(account, row)">编辑</el-button>
                      <el-button text type="danger" :disabled="mutating" @click="deleteManualEntry(account, row)">删除</el-button>
                    </template>
                    <span v-else-if="row.receipt_linked && !canReadBankReceipt">已关联</span>
                  </div>
                  <el-button v-else-if="canOpenCashSource(row)" text type="primary" @click="openCashSource(row)">查看来源</el-button>
                  <span v-else-if="!isLedgerSummaryRow(row)">—</span>
                </template>
              </el-table-column>
              <template #empty>
                <StatePanel v-if="loading" state="loading" title="正在加载账户流水" />
                <StatePanel v-else-if="loadError" state="error" title="账户流水加载失败" action-label="重试" @action="loadLedger" />
                <StatePanel
                  v-else-if="hasActiveSearch"
                  title="没有找到匹配流水"
                  description="尝试缩短关键词，或清除部分筛选条件。"
                  action-label="清空筛选"
                  @action="clearLedgerSearch"
                />
                <StatePanel v-else title="暂无账户流水" description="设置期初余额后，可登记或查看该账户的资金流水。" />
              </template>
            </el-table>
            <template v-if="result && result.total > pageSize" #footer>
              <el-pagination
                v-model:current-page="page"
                :page-size="pageSize"
                :total="result.total"
                :pager-count="5"
                layout="prev, pager, next"
              />
            </template>
          </DataTableShell>
          <p class="bank-ledger-note">
            已归属此账户的业务收付款会自动列入。登记前请先核对账户流水，避免重复入账。
          </p>
        </template>
      </el-tab-pane>
    </el-tabs>
    </template>
    </template>

    <section v-else-if="canReadPayments" aria-label="待核对付款">
      <el-alert
        v-if="activeSection === 'payments'"
        title="按实际付款流水查看费用、项目成本和外协付款，包含现金及其他公司账户；各银行账户余额仍以账户流水为准。"
        type="info"
        :closable="false"
        show-icon
      />
      <el-alert
        v-else
        :title="activeSection === 'unassigned' ? '这些已付款尚未关联公司账户，不参与账户余额计算。补录付款账户后会进入对应账户。' : '这些历史已付款缺少可核实的日期，不参与账户余额计算。核实实际付款日期后会进入对应账户。'"
        type="info"
        :closable="false"
        show-icon
      />
      <ExpenditureTable
        view="disbursements"
        :refresh-key="0"
        :payment-queue="activeSection === 'unassigned' ? 'unassigned' : activeSection === 'undated' ? 'undated' : undefined"
        @manage-expense="openExpenseSource"
      />
    </section>

    <el-dialog
      v-model="openingDialogVisible"
      :title="(openingTarget?.name || '') + ' · 期初余额'"
      width="min(94vw, 520px)"
      :close-on-click-modal="false"
    >
      <el-alert
        class="dialog-note"
        type="info"
        :closable="false"
        title="期初余额是所选日期开始时的账户余额。该日期及之后的流水会参与计算；此前 ERP 记录不会重复叠加，也不会被修改。"
      />
      <el-form ref="openingFormRef" :model="openingForm" :rules="openingRules" label-position="top">
        <el-form-item label="期初日期" prop="entry_date" required>
          <el-date-picker v-model="openingForm.entry_date" type="date" value-format="YYYY-MM-DD" :clearable="false" style="width: 100%" />
        </el-form-item>
        <el-form-item label="期初余额" prop="amount" required>
          <el-input-number v-model="openingForm.amount" :min="0" :precision="2" :controls="false" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="openingDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="mutating" @click="saveOpeningBalance">保存期初余额</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="entryDialogVisible"
      :title="(entryTarget?.name || '') + (entryEditingId ? ' · 编辑手工流水' : ' · 登记台账')"
      width="min(94vw, 680px)"
      :close-on-click-modal="false"
      @closed="resetEntryForm"
    >
      <el-alert
        class="dialog-note"
        :type="entryEditingId || entryPurpose === 'manual' ? 'warning' : 'info'"
        :closable="false"
        :title="entryEditingId ? '修改日期、收支方向或金额会重新计算该账户后续余额。' : entryPurposeHint"
      />
      <el-form ref="entryFormRef" :model="entryForm" :rules="entryRules" label-position="top" class="entry-form">
        <el-form-item v-if="!entryEditingId" label="登记类型" required>
          <el-select v-model="entryPurpose" style="width: 100%" @change="resetEntryPurposeFields">
            <el-option label="手工收支" value="manual" />
            <el-option v-if="canCreateProjectCost" label="项目成本付款" value="project_cost" />
            <el-option :label="MAIN_BUSINESS_INCOME" value="receipt" />
          </el-select>
        </el-form-item>
        <el-row :gutter="16">
          <el-col :xs="24" :sm="12">
            <el-form-item :label="entryPurpose === 'receipt' ? '收款日期' : entryPurpose === 'project_cost' ? '付款日期' : '日期'" prop="entry_date" required>
              <el-date-picker v-model="entryForm.entry_date" type="date" value-format="YYYY-MM-DD" :clearable="false" :disabled-date="isEntryDateDisabled" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="entryPurpose === 'manual'" :xs="24" :sm="12">
            <el-form-item label="收支方向" prop="direction" required>
              <el-select v-model="entryForm.direction" style="width: 100%">
                <el-option label="收入" value="income" />
                <el-option label="支出" value="expense" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :xs="24" :sm="12">
            <el-form-item label="金额" prop="amount" required>
              <el-input-number v-model="entryForm.amount" :min="0.01" :precision="2" :controls="false" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="entryPurpose !== 'receipt'" :xs="24" :sm="12">
            <el-form-item label="分类" prop="category" :required="entryPurpose === 'project_cost'" :rules="entryPurpose === 'project_cost' ? categoryRules : []">
              <el-select v-model="entryForm.category" filterable allow-create default-first-option clearable placeholder="选择或填写分类" style="width: 100%">
                <el-option v-for="category in categoryOptions" :key="category" :label="category" :value="category" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <FinanceOwnership v-if="entryPurpose==='manual'" v-model="ownership" :category="financeCategories.find(c=>c.name===entryForm.category)" />
        <el-form-item label="摘要（选填）" prop="summary">
          <el-input v-model="entryForm.summary" maxlength="255" placeholder="自行填写；不填写则留空" />
        </el-form-item>
        <el-row :gutter="16">
          <el-col :xs="24" :sm="12">
            <el-form-item label="对方户名">
              <el-autocomplete
                v-model="entryForm.counterparty_name"
                :fetch-suggestions="fetchCounterpartySuggestions"
                :trigger-on-focus="false"
                :debounce="250"
                clearable
                :maxlength="entryPurpose === 'project_cost' ? 200 : 255"
                placeholder="搜索供应商或公司账户，也可手动输入户名"
                style="width: 100%"
                @input="handleCounterpartyNameInput"
                @select="selectCounterparty"
              >
                <template #default="{ item }">
                  <div class="supplier-option">
                    <span>{{ item.name }}</span>
                    <span>{{ item.sourceLabel }}</span>
                  </div>
                </template>
              </el-autocomplete>
              <div class="form-hint">选择供应商会建立供应商关联；选择公司账户或手动输入只保存户名。</div>
            </el-form-item>
          </el-col>
          <el-col v-if="entryPurpose === 'manual'" :xs="24" :sm="12">
            <el-form-item label="对方账号">
              <el-input v-model="entryForm.counterparty_account" maxlength="200" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="24">
            <el-form-item label="关联订单" prop="order_id" :required="entryPurpose === 'project_cost'" :rules="entryPurpose === 'project_cost' ? orderRules : []">
              <el-select
                v-model="entryForm.order_id"
                filterable
                remote
                clearable
                :remote-method="searchOrderOptions"
                :loading="ordersLoading"
                placeholder="搜索订单编号或项目名称"
                style="width: 100%"
                @change="selectOrder"
                @visible-change="open => { if (open && !orderOptions.length) void searchOrderOptions('') }"
              >
                <el-option v-for="order in orderOptions" :key="order.id" :label="`${order.doc_no} · ${order.project_name}`" :value="order.id">
                  <div class="order-option">
                    <strong>{{ order.doc_no }}</strong>
                    <span>{{ order.project_name }} · {{ order.department || '未设置部门/科室' }}</span>
                  </div>
                </el-option>
              </el-select>
              <div class="form-hint">{{ entryPurpose === 'manual' ? '选择订单后自动带入项目和部门/科室。' : '项目和部门/科室由所选订单带入。' }}</div>
            </el-form-item>
          </el-col>
          <el-col v-if="entryPurpose === 'manual'" :xs="24" :sm="12">
            <el-form-item label="项目">
              <el-input v-model="entryForm.project_name" maxlength="255" :disabled="!!entryForm.order_id" />
            </el-form-item>
          </el-col>
          <el-col v-if="entryPurpose === 'manual'" :xs="24" :sm="12">
            <el-form-item label="部门/科室">
              <el-input v-model="entryForm.department" maxlength="255" :disabled="!!entryForm.order_id" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="entryDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="mutating" @click="submitEntry">{{ entryEditingId ? '保存修改' : entryPurpose === 'receipt' ? '登记收款' : entryPurpose === 'project_cost' ? '登记付款' : '登记流水' }}</el-button>
      </template>
    </el-dialog>
    <SalaryPaymentClaimDialog
      v-model="salaryClaimVisible"
      :bank-entry-id="salaryClaimEntryId"
      @completed="loadLedger"
    />
    <AerialReceiptMatchDialog
      v-model="aerialReceiptMatchVisible"
      :bank-entry-id="aerialReceiptBankEntryId"
      @completed="loadLedger"
    />
  </AppPage>
</template>

<script setup lang="ts">
import VehicleMatches from '@/components/payments/VehicleMatches.vue'
import FinanceOwnership from '@/components/payments/FinanceOwnership.vue'
import {draft,payload as linkPayload} from '@/api/vehicleFinance'
const ownership=ref(draft())
import OwnershipFilters from '@/components/payments/OwnershipFilters.vue'
import {description,type Filters} from '@/api/vehicleFinance'
const ownershipFilters=ref<Filters>({})
import VehicleReconciliation from './VehicleReconciliation.vue'
import {download} from '@/api/vehicleFinance'
async function exportLedger(){
  const filters={...appliedFilters.value}
  if(!isAllAccountsScope.value)filters.account_id=activeAccountId.value
  const data:unknown[][]=[['日期','账户','流水 ID','分类','收入','支出','车辆及人员归属']]
  for(let i=1;;i++){
    const r=await searchBankLedgers({...filters,page:i,page_size:200})
    for(const row of r.items)data.push([row.entry_date,row.account_label,row.id,row.category,row.income_amount,row.expense_amount,description(row)])
    if(i*200>=r.total)break
  }
  download('台账筛选结果',data)
}
import { computed, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import {
  accountTypeLabels,
  createBankLedgerEntry,
  createBankProjectCost,
  deleteBankLedgerEntry,
  getBankLedger,
  getBankLedgerOrderOptions,
  getBankLedgerSupplierOptions,
  getCompanyAccountOptions,
  searchBankLedgers,
  setBankLedgerOpeningBalance,
  updateBankLedgerEntry,
  type BankLedgerEntryUpdate,
  type BankLedgerResult,
  type BankLedgerSearchFilters,
  type BankLedgerSearchResult,
  type BankLedgerOrderOption,
  type BankLedgerPurpose,
  type BankLedgerSupplierOption,
  type CompanyAccount,
  type BankLedgerRow,
} from '@/api/companyAccounts'
import { getFinanceCategories, type FinanceCategoryOption } from '@/api/financeCategories'
import { AppPage, DataTableShell, PageHeader, StatePanel } from '@/components/ui'
import { useAuthStore } from '@/stores/auth'
import { businessToday } from '@/utils/datetime'
import { getErrorMessage } from '@/utils/error'
import { newRequestId } from '@/utils/requestId'
import { latestRequest } from '@/utils/expenditure'
import { expenditureSourceTarget } from '@/utils/expenditure'
import { formatMoney } from '@/utils/format'
import { confirmBankReceiptUnlink } from '@/utils/bankReceiptUnlink'
import ExpenditureTable from '@/components/payments/ExpenditureTable.vue'
import SalaryPaymentClaimDialog from '@/components/SalaryPaymentClaimDialog.vue'
import AerialReceiptMatchDialog from '@/components/aerial/AerialReceiptMatchDialog.vue'

const INTERNAL_TRANSFER_CATEGORY = '内部账户调拨'
const MAIN_BUSINESS_INCOME = '主营业务收入'
const INCOME_CATEGORIES = [
  MAIN_BUSINESS_INCOME, '其他业务收入', '其他收入', '利息收入',
  '借款', '张江', '投标保证金', '过账', INTERNAL_TRANSFER_CATEGORY,
]
const ALL_ACCOUNTS_SCOPE = '__all_accounts__'
type CounterpartySuggestion = {
  id: string
  name: string
  value: string
  source: 'supplier' | 'company_account'
  sourceLabel: string
}
type EntryBalanceSnapshot = {
  entry_date: string
  direction: 'income' | 'expense'
  amount: number
}

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const canReadPayments = computed(() => auth.can('expense:read'))
const canClaimSalary = computed(() => auth.can('salary:pay'))
const canMatchAerialReceipt = computed(() => auth.canAll(['aerial:finance', 'company_account:ledger_read']))
const canReadAccounts = computed(() => auth.canAll(['company_account:read', 'expense:read', 'company_account:ledger_read']))
const canReadBankReceipt = computed(() => auth.canAll(['payment:read', 'company_account:ledger_read']))
const canUnlinkBankReceipt = computed(() => canReadBankReceipt.value && auth.can('payment:void'))
type LedgerSection = 'accounts' | 'payments' | 'unassigned' | 'undated'
const activeSection = computed<LedgerSection>({
  get: () => {
    const section = route.query.section
    if (!canReadAccounts.value && section !== 'unassigned' && section !== 'undated') return 'payments'
    return section === 'payments' || section === 'unassigned' || section === 'undated' ? section : 'accounts'
  },
  set: section => { void router.replace({ path: '/bank-ledger', query: section === 'accounts' ? {} : { section } }) },
})
function openExpenseSource(id: string) {
  void router.push({ path: '/expenses', query: { expense_id: id, return_to: 'bank' } })
}
function openExpenseCreate(account: CompanyAccount) {
  void router.push({ path: '/expenses', query: { action: 'create', account_id: account.id, return_to: 'bank' } })
}
function canOpenCashSource(row: BankLedgerRow) {
  if (row.source_kind === 'receipt') return !!row.document_id && auth.canAll(['order:read', 'payment:read'])
  return row.source_kind === 'expense' && !!row.source_id
    || !!(row.source_kind && row.source_id && expenditureSourceTarget(row as BankLedgerRow & { source_kind: string }))
}
function openCashSource(row: BankLedgerRow) {
  if (row.source_kind === 'receipt' && row.document_id) {
    void router.push({ name: 'OrderDetail', params: { id: row.document_id }, query: { tab: 'changes' } })
    return
  }
  if (row.source_kind === 'expense' && row.source_id) return openExpenseSource(row.source_id)
  const target = row.source_kind && row.source_id ? expenditureSourceTarget(row as BankLedgerRow & { source_kind: string }) : null
  if (target) void router.push(target)
}
const canCreateEntry = computed(() => auth.can('company_account:ledger_create'))
const canCreateProjectCost = computed(() => auth.canAll(['company_account:select', 'expense:create']))
const canSetOpeningBalance = computed(() => auth.can('company_account:opening_balance_set'))
const salaryClaimVisible = ref(false)
const salaryClaimEntryId = ref<string | null>(null)
const aerialReceiptMatchVisible = ref(false)
const aerialReceiptBankEntryId = ref<string | null>(null)
function openSalaryClaim(entryId: string) {
  salaryClaimEntryId.value = entryId
  salaryClaimVisible.value = true
}
function openAerialReceiptMatch(entryId: string) {
  aerialReceiptBankEntryId.value = entryId
  aerialReceiptMatchVisible.value = true
}
const accounts = shallowRef<CompanyAccount[]>([])
const allCompanyAccounts = shallowRef<CompanyAccount[]>([])
const accountsLoading = ref(true)
const accountsError = ref(false)
const activeAccountId = ref('')
const page = ref(1)
const pageSize = 20
const result = shallowRef<BankLedgerResult | null>(null)
const allResult = shallowRef<BankLedgerSearchResult | null>(null)
const searchDraft = reactive({
  keyword: '',
  date_range: null as string[] | null,
  direction: '' as '' | 'income' | 'expense',
  category: '',
  amount_min: null as number | null,
  amount_max: null as number | null,
  account_id: '',
})
const appliedFilters = shallowRef<BankLedgerSearchFilters>({})
const isAllAccountsScope = computed(() => activeAccountId.value === ALL_ACCOUNTS_SCOPE)
const searchScopeLabel = computed(() => {
  if (isAllAccountsScope.value) return '全部账户'
  const account = accounts.value.find(item => item.id === activeAccountId.value)
  return account ? accountTabLabel(account) : '选择账户'
})
const hasActiveSearch = computed(() => Object.values(appliedFilters.value).some(value => value !== undefined && value !== null && value !== ''))
const loading = ref(false)
const loadError = ref(false)
const requests = latestRequest()
const mutating = ref(false)
const openingDialogVisible = ref(false)
const openingTarget = ref<CompanyAccount | null>(null)
const openingFormRef = ref<FormInstance>()
const openingForm = reactive({ entry_date: '', amount: null as number | null })
const entryDialogVisible = ref(false)
const entryTarget = ref<CompanyAccount | null>(null)
const entryEditingId = ref('')
const entryBalanceSnapshot = shallowRef<EntryBalanceSnapshot | null>(null)
const entryFormRef = ref<FormInstance>()
const entryPurpose = ref<BankLedgerPurpose>('manual')
const entryForm = reactive({
  request_id: newRequestId(),
  entry_date: businessToday(),
  direction: 'expense' as 'income' | 'expense',
  amount: null as number | null,
  summary: '',
  counterparty_account: '',
  counterparty_name: '',
  counterparty_supplier_id: '',
  category: '',
  project_name: '',
  department: '',
  order_id: '',
})
const selectedCounterpartyName = ref('')
const ordersLoading = ref(false)
const orderOptions = shallowRef<BankLedgerOrderOption[]>([])
const financeCategories = shallowRef<FinanceCategoryOption[]>([])
let orderSearchSequence = 0
const searchCategoryOptions = computed(() => Array.from(new Set([
  ...INCOME_CATEGORIES,
  '客户收款',
  '期初余额',
  ...financeCategories.value.map(category => category.name),
])))
const categoryOptions = computed(() => {
  if (entryPurpose.value === 'project_cost') {
    return financeCategories.value
      .map(category => category.name)
      .filter(category => category !== INTERNAL_TRANSFER_CATEGORY)
  }
  if (entryForm.direction === 'income') return Array.from(new Set([...INCOME_CATEGORIES,...financeCategories.value.filter(c=>c.vehicle_required).map(c=>c.name)]))
  return Array.from(new Set([
    ...financeCategories.value.map(category => category.name),
    INTERNAL_TRANSFER_CATEGORY,
  ]))
})
const entryPurposeHint = computed(() => ({
  manual: '适用于手续费、利息等独立流水。已在系统登记的业务收付款请勿重复补录。',
  project_cost: '按实际已付款金额登记，同时计入所选订单的项目成本。已有应付款请从应付账款登记付款。',
  receipt: '到账流水会进入应收管理的收款记录，关联合同后计入回款。',
})[entryPurpose.value])
const categoryRules = [{ required: true, whitespace: true, message: '请选择或填写成本分类', trigger: 'change' }]
const orderRules = [{ required: true, message: '请选择关联订单', trigger: 'change' }]
const openingRules = {
  entry_date: [{ required: true, message: '请选择期初日期', trigger: 'change' }],
  amount: [{ required: true, type: 'number', min: 0, message: '请填写不小于零的期初余额', trigger: 'change' }],
}
const entryRules = {
  entry_date: [{ required: true, message: '请选择日期', trigger: 'change' }],
  direction: [{ required: true, message: '请选择收支方向', trigger: 'change' }],
  amount: [{ required: true, type: 'number', min: 0.01, message: '金额必须大于零', trigger: 'change' }],
}

function accountTabLabel(account: CompanyAccount) {
  const label = account.label
  return account.account_type === 'bank' ? label : accountTypeLabels[account.account_type] + ' · ' + label
}

function money(value: number | null | undefined, emptyLabel: string) {
  return value === null || value === undefined ? emptyLabel : formatMoney(value)
}

function ledgerSummary(row: BankLedgerRow) {
  const summary = row.summary?.trim() || ''
  const remark = row.remark?.trim() || ''
  if (!summary) return remark
  if (!remark || remark === summary) return summary
  return `${summary}；${remark}`
}

function ledgerRowClassName({ row }: { row: BankLedgerRow }) {
  if (row.entry_type === 'yearly_total') return 'yearly-total-row'
  return row.entry_type === 'monthly_total' ? 'monthly-total-row' : ''
}

function isLedgerSummaryRow(row: BankLedgerRow) {
  return row.entry_type === 'monthly_total' || row.entry_type === 'yearly_total'
}

function isEntryDateDisabled(value: Date) {
  const candidate = [value.getFullYear(), String(value.getMonth() + 1).padStart(2, '0'), String(value.getDate()).padStart(2, '0')].join('-')
  const openingDate = result.value?.opening_balance?.entry_date
  return candidate > businessToday() || (!!openingDate && candidate < openingDate)
}

function selectAccount(id: string | number) {
  const nextAccountId = String(id)
  page.value = 1
  if (nextAccountId !== ALL_ACCOUNTS_SCOPE && appliedFilters.value.account_id) {
    const nextFilters = { ...appliedFilters.value }
    delete nextFilters.account_id
    appliedFilters.value = nextFilters
    searchDraft.account_id = ''
  }
  activeAccountId.value = nextAccountId
}

function showAccountLedger(accountId: string) {
  selectAccount(accountId)
}

function buildLedgerSearchFilters(includeAccount: boolean): BankLedgerSearchFilters {
  const [start_date, end_date] = searchDraft.date_range ?? []
  const filters: BankLedgerSearchFilters = {
    ...ownershipFilters.value,
    keyword: searchDraft.keyword.trim() || undefined,
    start_date,
    end_date,
    direction: searchDraft.direction || undefined,
    category: searchDraft.category || undefined,
    amount_min: searchDraft.amount_min ?? undefined,
    amount_max: searchDraft.amount_max ?? undefined,
  }
  if (includeAccount && searchDraft.account_id) filters.account_id = searchDraft.account_id
  return filters
}

function applyLedgerSearch() {
  if (searchDraft.amount_min !== null && searchDraft.amount_max !== null && searchDraft.amount_min > searchDraft.amount_max) {
    ElMessage.warning('最低金额不能大于最高金额')
    return
  }
  appliedFilters.value = buildLedgerSearchFilters(isAllAccountsScope.value)
  page.value = 1
}

function clearLedgerSearch() {
  ownershipFilters.value={}
  Object.assign(searchDraft, {
    keyword: '', date_range: null, direction: '', category: '',
    amount_min: null, amount_max: null, account_id: '',
  })
  appliedFilters.value = {}
  page.value = 1
}

async function loadAccounts() {
  accountsLoading.value = true
  accountsError.value = false
  try {
    const accountOptions = await getCompanyAccountOptions()
    allCompanyAccounts.value = accountOptions
    accounts.value = accountOptions.filter(account =>
      ['bank', 'wechat', 'alipay', 'cash', 'other'].includes(account.account_type),
    )
    const firstAccount = accounts.value.find(account => account.id === route.query.account_id)
      ?? accounts.value.find(account => account.is_default && account.is_active)
      ?? accounts.value.find(account => account.is_active) ?? accounts.value[0]
    if (firstAccount) selectAccount(firstAccount.id)
    if (typeof route.query.entry_date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(route.query.entry_date)) {
      searchDraft.date_range = [route.query.entry_date, route.query.entry_date]
      applyLedgerSearch()
    }
  } catch {
    accountsError.value = true
  } finally {
    accountsLoading.value = false
  }
}

async function loadFinanceCategories() {
  try {
    financeCategories.value = await getFinanceCategories()
  } catch {
    financeCategories.value = []
  }
}

async function loadLedger() {
  if (!activeAccountId.value) return
  const request = requests.begin()
  loading.value = true
  loadError.value = false
  result.value = null
  allResult.value = null
  try {
    const params = { page: page.value, page_size: pageSize }
    if (isAllAccountsScope.value) {
      const data = await searchBankLedgers({ ...params, ...appliedFilters.value })
      if (requests.isCurrent(request)) allResult.value = data
    } else {
      const filters = { ...appliedFilters.value }
      delete filters.account_id
      const data = await getBankLedger(activeAccountId.value, { ...params, ...filters })
      if (requests.isCurrent(request)) result.value = data
    }
  } catch {
    if (requests.isCurrent(request)) loadError.value = true
  } finally {
    if (requests.isCurrent(request)) loading.value = false
  }
}

function openOpeningBalance(account: CompanyAccount) {
  openingTarget.value = account
  openingForm.entry_date = result.value?.opening_balance?.entry_date || ''
  openingForm.amount = result.value?.opening_balance?.amount ?? null
  openingDialogVisible.value = true
  openingFormRef.value?.clearValidate()
}

async function saveOpeningBalance() {
  if (!openingTarget.value || !await openingFormRef.value?.validate().catch(() => false)) return
  if (openingForm.amount === null || openingForm.amount < 0) return
  const current = result.value?.opening_balance
  if (current && (current.entry_date !== openingForm.entry_date || current.amount !== openingForm.amount)) {
    const confirmed = await ElMessageBox.confirm(
      '修改期初余额或日期后，该日期之后的账户流水余额会重新计算。',
      '确认调整期初余额',
      { type: 'warning', confirmButtonText: '确认保存', cancelButtonText: '取消' },
    ).then(() => true).catch(() => false)
    if (!confirmed) return
  }
  mutating.value = true
  try {
    await setBankLedgerOpeningBalance(openingTarget.value.id, {
      entry_date: openingForm.entry_date,
      amount: openingForm.amount,
    })
    ElMessage.success('期初余额已保存')
    openingDialogVisible.value = false
    page.value = 1
    await loadLedger()
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '保存期初余额失败'))
  } finally {
    mutating.value = false
  }
}

function openEntry(account: CompanyAccount) {
  if (!result.value?.opening_balance) {
    ElMessage.warning('请先设置该账户的期初余额')
    return
  }
  if (!account.is_active) {
    ElMessage.warning('已停用账户不能登记新流水')
    return
  }
  entryTarget.value = account
  resetEntryForm()
  entryDialogVisible.value = true
  entryFormRef.value?.clearValidate()
}

const returnToReceivables = ref(false)
function openReceivables(entryId: string, associate = false) {
  void router.push({ name: 'ReceivablesView', query: { section: 'payments', bank_entry_id: entryId, ...(associate ? { action: 'associate' } : {}) } })
}

async function cancelReceiptAssociation(entryId: string) {
  if (mutating.value) return
  mutating.value = true
  try {
    if (await confirmBankReceiptUnlink(entryId)) await loadLedger()
  } finally {
    mutating.value = false
  }
}

async function openGuidedReceipt() {
  if (route.query.action !== 'register_income' || !result.value || !canCreateEntry.value) return
  const account = accounts.value.find(item => item.id === activeAccountId.value)
  if (!account) return
  const { order_id: orderId, ...rest } = route.query
  delete rest.action
  await router.replace({ query: rest })
  openEntry(account)
  if (!entryDialogVisible.value) return
  returnToReceivables.value = true
  entryPurpose.value = 'receipt'
  resetEntryPurposeFields()
  if (typeof orderId === 'string' && orderId) {
    orderOptions.value = [{ id: orderId, doc_no: '来源订单', project_name: '应收管理', department: null }]
    entryForm.order_id = orderId
  }
}

function openEditEntry(account: CompanyAccount, row: BankLedgerRow) {
  if (row.entry_type !== 'manual' || !canCreateEntry.value) return
  resetEntryForm()
  entryTarget.value = account
  entryEditingId.value = row.id
  entryPurpose.value = 'manual'
  entryForm.entry_date = row.entry_date
  const direction = row.income_amount > 0 ? 'income' : 'expense'
  const amount = direction === 'income' ? row.income_amount : row.expense_amount
  entryForm.direction = direction
  entryForm.amount = amount
  entryForm.summary = row.summary || ''
  entryForm.counterparty_account = row.counterparty_account || ''
  entryForm.counterparty_name = row.counterparty_name || ''
  entryForm.counterparty_supplier_id = row.counterparty_supplier_id || ''
  ownership.value=draft(row)
  entryForm.category = row.category || ''
  entryForm.project_name = row.project_name || ''
  entryForm.department = row.department || ''
  entryForm.order_id = row.order_id || ''
  selectedCounterpartyName.value = entryForm.counterparty_name
  entryBalanceSnapshot.value = {
    entry_date: row.entry_date,
    direction,
    amount,
  }
  if (row.order_id) {
    orderOptions.value = [{
      id: row.order_id,
      doc_no: '当前关联订单',
      project_name: row.project_name || '未设置项目',
      department: row.department,
    }]
    void searchOrderOptions(row.project_name || '')
  }
  entryDialogVisible.value = true
  entryFormRef.value?.clearValidate()
}

async function deleteManualEntry(account: CompanyAccount, row: BankLedgerRow) {
  if (mutating.value || row.entry_type !== 'manual' || !canCreateEntry.value) return
  const direction = row.income_amount > 0 ? '收入' : '支出'
  const amount = row.income_amount > 0 ? row.income_amount : row.expense_amount
  const summary = row.summary?.trim() || '无摘要'
  mutating.value = true
  try {
    const confirmed = await ElMessageBox.confirm(
      `将删除 ${row.entry_date} 的手工${direction}流水：${summary}，金额 ${formatMoney(amount)}。删除后该账户流水余额会重新计算。此操作不会删除来源业务记录。`,
      '确认删除手工流水',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    ).then(() => true).catch(() => false)
    if (!confirmed) return

    await deleteBankLedgerEntry(account.id, row.id)
    ElMessage.success('手工流水已删除，账户余额已重新计算')
    const nextTotal = (result.value?.total ?? 1) - 1
    if (page.value > 1 && nextTotal <= (page.value - 1) * pageSize) {
      page.value -= 1
    } else {
      await loadLedger()
    }
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '删除手工流水失败'))
  } finally {
    mutating.value = false
  }
}

function resetEntryForm() {
  ownership.value=draft()
  returnToReceivables.value = false
  entryEditingId.value = ''
  entryBalanceSnapshot.value = null
  entryPurpose.value = 'manual'
  entryForm.request_id = newRequestId()
  entryForm.entry_date = businessToday()
  entryForm.direction = 'expense'
  entryForm.amount = null
  entryForm.summary = ''
  entryForm.counterparty_account = ''
  entryForm.counterparty_name = ''
  entryForm.counterparty_supplier_id = ''
  selectedCounterpartyName.value = ''
  resetEntryPurposeFields()
}

function resetEntryPurposeFields() {
  entryForm.request_id = newRequestId()
  entryForm.category = entryPurpose.value === 'receipt' ? MAIN_BUSINESS_INCOME : ''
  if (entryPurpose.value === 'receipt') entryForm.direction = 'income'
  entryForm.project_name = ''
  entryForm.department = ''
  entryForm.order_id = ''
  orderSearchSequence++
  ordersLoading.value = false
  orderOptions.value = []
  entryFormRef.value?.clearValidate(['category', 'order_id'])
}

async function fetchCounterpartySuggestions(query: string, callback: (items: CounterpartySuggestion[]) => void) {
  const keyword = query.trim()
  let suppliers: BankLedgerSupplierOption[] = []
  try {
    suppliers = await getBankLedgerSupplierOptions(keyword || undefined)
  } catch {
    // Keep company-account suggestions available if the supplier lookup fails.
  }
  const supplierSuggestions: CounterpartySuggestion[] = suppliers.map(supplier => ({
    id: supplier.id,
    name: supplier.name,
    value: supplier.name,
    source: 'supplier',
    sourceLabel: `供应商 · ${supplier.vendor_no}`,
  }))
  const accountSuggestions: CounterpartySuggestion[] = allCompanyAccounts.value
    .filter(account => account.is_active
      && account.id !== entryTarget.value?.id
      && account.name.toLocaleLowerCase().includes(keyword.toLocaleLowerCase()))
    .map(account => ({
      id: account.id,
      name: account.name,
      value: account.name,
      source: 'company_account',
      sourceLabel: `公司账户 · ${accountTypeLabels[account.account_type]}`,
    }))
  callback([...supplierSuggestions, ...accountSuggestions].slice(0, 50))
}

function selectCounterparty(item: CounterpartySuggestion) {
  entryForm.counterparty_name = item.name
  entryForm.counterparty_supplier_id = item.source === 'supplier' ? item.id : ''
  selectedCounterpartyName.value = item.name
}

function handleCounterpartyNameInput(value: string) {
  if (value !== selectedCounterpartyName.value) {
    entryForm.counterparty_supplier_id = ''
    selectedCounterpartyName.value = ''
  }
}

async function searchOrderOptions(keyword: string) {
  const sequence = ++orderSearchSequence
  ordersLoading.value = true
  try {
    const orders = await getBankLedgerOrderOptions(keyword.trim(), entryPurpose.value)
    if (sequence !== orderSearchSequence) return
    const selectedOrder = orderOptions.value.find(order => order.id === entryForm.order_id)
    orderOptions.value = selectedOrder && !orders.some(order => order.id === selectedOrder.id)
      ? [selectedOrder, ...orders]
      : orders
  } catch {
    if (sequence === orderSearchSequence) orderOptions.value = orderOptions.value.filter(order => order.id === entryForm.order_id)
  } finally {
    if (sequence === orderSearchSequence) ordersLoading.value = false
  }
}

function selectOrder(orderId: string | undefined) {
  if (!orderId) {
    entryForm.project_name = ''
    entryForm.department = ''
    return
  }
  const order = orderOptions.value.find(item => item.id === orderId)
  if (!order) return
  entryForm.project_name = order.project_name
  entryForm.department = order.department || ''
}

async function submitEntry() {
  if (mutating.value || !entryTarget.value) return
  const accountId = entryTarget.value.id
  mutating.value = true
  try {
    if (!await entryFormRef.value?.validate().catch(() => false)) return
    if (entryForm.amount === null || entryForm.amount <= 0) return
    const manualPayload: BankLedgerEntryUpdate = {
      ...linkPayload(ownership.value),
      entry_date: entryForm.entry_date,
      direction: entryForm.direction,
      amount: entryForm.amount,
      summary: entryForm.summary.trim(),
      counterparty_account: entryForm.counterparty_account.trim() || undefined,
      counterparty_name: entryForm.counterparty_name.trim() || undefined,
      counterparty_supplier_id: entryForm.counterparty_supplier_id || undefined,
      category: entryForm.category.trim() || undefined,
      project_name: entryForm.project_name.trim() || undefined,
      department: entryForm.department.trim() || undefined,
      order_id: entryForm.order_id || undefined,
    }
    const original = entryBalanceSnapshot.value
    if (entryEditingId.value && original && (
      original.entry_date !== manualPayload.entry_date
      || original.direction !== manualPayload.direction
      || original.amount !== manualPayload.amount
    )) {
      const confirmed = await ElMessageBox.confirm(
        '修改日期、收支方向或金额后，该流水将重新参与余额计算，账户后续余额也会随之变化。',
        '确认修改流水金额信息',
        { type: 'warning', confirmButtonText: '确认修改', cancelButtonText: '取消' },
      ).then(() => true).catch(() => false)
      if (!confirmed) return
    }

    const payload = {
      request_id: entryForm.request_id,
      entry_date: entryForm.entry_date,
      amount: entryForm.amount,
      summary: entryForm.summary.trim(),
      order_id: entryForm.order_id,
    }
    if (entryEditingId.value) {
      await updateBankLedgerEntry(accountId, entryEditingId.value, manualPayload)
      ElMessage.success('手工流水已更新，账户余额已重新计算')
    } else if (entryPurpose.value === 'project_cost') {
      await createBankProjectCost(accountId, {
        ...payload,
        category: entryForm.category.trim(),
        supplier_id: entryForm.counterparty_supplier_id || undefined,
        counterparty_name: entryForm.counterparty_name.trim() || undefined,
      })
      ElMessage.success('付款已登记，项目成本已更新')
    } else {
      const row = await createBankLedgerEntry(accountId, {
        ...manualPayload,
        request_id: entryForm.request_id,
      })
      const isMainIncome = manualPayload.direction === 'income' && manualPayload.category === MAIN_BUSINESS_INCOME
      ElMessage.success(isMainIncome ? '收入已登记，可在应收管理关联合同' : '台账流水已登记')
      if (isMainIncome && returnToReceivables.value && auth.can('payment:read')) {
        entryDialogVisible.value = false
        openReceivables(row.id, true)
        return
      }
    }
    entryDialogVisible.value = false
    page.value = 1
    await loadLedger()
  } catch (error) {
    ElMessage.error(getErrorMessage(error, entryEditingId.value ? '编辑台账流水失败' : '登记台账失败'))
  } finally {
    mutating.value = false
  }
}

watch([activeAccountId, page, appliedFilters], loadLedger)
watch(result, () => { void openGuidedReceipt() })
onMounted(() => {
  void loadFinanceCategories()
  if (canReadAccounts.value) void loadAccounts()
})
</script>

<style scoped>
.bank-ledger-search {
  margin-bottom: var(--ui-space-4);
  padding: var(--ui-space-4);
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-radius-sm);
  background: var(--ui-surface);
}
.bank-ledger-search-scope { margin-bottom: var(--ui-space-3); color: var(--ui-text-secondary); }
.bank-ledger-search-scope strong { color: var(--ui-text); }
.bank-ledger-search-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 250px), 1fr));
  gap: var(--ui-space-3);
  align-items: end;
}
.bank-ledger-search-row :deep(.el-form-item) { min-width: 0; margin: 0; }
.bank-ledger-search-row :deep(.el-form-item__content),
.bank-ledger-search-row :deep(.el-select),
.bank-ledger-search-row :deep(.el-date-editor) { width: 100%; min-width: 0; }
.bank-ledger-search-advanced { grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr)); margin-top: var(--ui-space-3); }
.bank-ledger-amount-range { display: flex; align-items: center; gap: var(--ui-space-2); width: 100%; }
.bank-ledger-amount-range :deep(.el-input-number) { flex: 1; min-width: 0; }
.bank-ledger-search-buttons { display: flex; gap: var(--ui-space-2); }
.bank-ledger-result-summary { margin-top: var(--ui-space-4); }
.bank-account-tabs { min-width: 0; }
.bank-account-tabs :deep(.el-tabs__item) { height: 44px; }
.bank-account-label {
  display: inline-block;
  max-width: clamp(125px, 48vw, 260px);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.bank-account-status { margin-left: var(--ui-space-2); }
.bank-ledger-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--ui-space-4);
  margin-bottom: var(--ui-space-4);
}
.bank-ledger-buttons { display: flex; flex: 0 0 auto; gap: var(--ui-space-2); }
.ledger-row-actions { display: flex; align-items: center; gap: var(--ui-space-2); }
.ledger-row-actions :deep(.el-button + .el-button) { margin-left: 0; }
.bank-ledger-table :deep(.el-table__body tr.monthly-total-row > td.el-table__cell) {
  background-color: #e8f5e9 !important;
  color: #b71c1c !important;
  font-weight: 700;
}
.bank-ledger-table :deep(.el-table__body tr.monthly-total-row .cell) {
  color: #b71c1c !important;
  font-weight: 700;
}
.bank-ledger-table :deep(.el-table__body tr.monthly-total-row:hover > td.el-table__cell) {
  background-color: #dff0e3 !important;
}
.bank-ledger-table :deep(.el-table__body tr.yearly-total-row > td.el-table__cell) {
  background-color: #e3f2fd !important;
  color: #0d47a1 !important;
  font-weight: 700;
}
.bank-ledger-table :deep(.el-table__body tr.yearly-total-row .cell) {
  color: #0d47a1 !important;
  font-weight: 700;
}
.bank-ledger-table :deep(.el-table__body tr.yearly-total-row:hover > td.el-table__cell) {
  background-color: #d6eaf8 !important;
}
.bank-ledger-hint, .bank-ledger-note {
  margin: 0;
  color: var(--ui-text-secondary);
  line-height: 1.6;
}
.bank-ledger-summary {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr));
  gap: var(--ui-space-4);
  margin: 0 0 var(--ui-space-4);
  padding: var(--ui-space-4);
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-radius-sm);
  background: var(--ui-surface);
}
.bank-ledger-summary dt { color: var(--ui-text-secondary); margin-bottom: var(--ui-space-2); }
.bank-ledger-summary dd {
  margin: 0;
  color: var(--ui-text);
  font-size: var(--ui-font-size-title);
  font-weight: var(--ui-font-weight-semibold);
  font-variant-numeric: tabular-nums;
}
.bank-ledger-note { margin-top: var(--ui-space-3); }
.dialog-note { margin-bottom: var(--ui-space-4); }
.entry-form :deep(.el-input-number) { width: 100%; }
.form-hint {
  margin-top: var(--ui-space-1);
  color: var(--ui-text-secondary);
  font-size: 12px;
  line-height: 1.5;
}
.supplier-option, .order-option {
  display: flex;
  justify-content: space-between;
  gap: var(--ui-space-3);
  min-width: 0;
}
.supplier-option span:last-child, .order-option span {
  overflow: hidden;
  color: var(--ui-text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 900px) {
  .bank-ledger-search-row,
  .bank-ledger-search-advanced { grid-template-columns: minmax(0, 1fr); }
  .bank-ledger-search-buttons { width: 100%; }
  .bank-ledger-search-buttons :deep(.el-button) { flex: 1; min-height: 44px; }
  .bank-ledger-search :deep(.el-input__wrapper),
  .bank-ledger-search :deep(.el-select__wrapper) { min-height: 44px; }
  .bank-ledger-actions { align-items: flex-start; flex-direction: column; }
  .bank-ledger-buttons { width: 100%; }
  .bank-ledger-buttons :deep(.el-button) { flex: 1; }
}
</style>
