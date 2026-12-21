<template>
  <div class="page">
    <el-button text @click="goBack" style="font-size: 16px">
      <el-icon><ArrowLeft /></el-icon> 返回订单
    </el-button>

    <div class="page-title-row">
      <div>
        <h2 style="margin: 16px 0 4px; color: var(--ad-text)">{{ isCreate ? '新建订单' : `编辑订单 ${order?.order_no || ''}` }}</h2>
        <div v-if="order" class="title-meta">
          <span>订单编号：{{ order.order_no }}</span>
          <el-tag :type="statusColor(order.status)" size="small">{{ statusLabel(order.status) }}</el-tag>
          <span v-if="order.source_quote_id">来源报价已锁定，只读引用</span>
        </div>
      </div>
      <div class="title-actions">
        <el-tag v-if="fromContract">{{ framework ? '保存后关联框架合同 '+framework.number : '框架合同尚未载入' }}</el-tag>
        <el-button @click="goBack">取消</el-button>
        <el-button v-if="isCreate && auth.can('order:change_status')" type="primary" plain
          :disabled="!canEdit || uploadingImages.size > 0" :loading="saving" @click="handleSave(true)">保存并确认</el-button>
        <el-button type="primary" :loading="saving" :disabled="!canEdit || uploadingImages.size > 0" @click="handleSave()">
          {{ isCreate ? '保存为待确认' : '保存订单' }}
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="itemEditability && !canEdit"
      type="warning"
      :closable="false"
      style="margin-bottom: 16px"
      title="当前订单不可编辑"
    >
      <template #default>
        <span v-for="(reason, index) in itemEditability.lock_reasons" :key="reason.code">
          <span v-if="index">；</span>{{ reason.message }}
        </span>
      </template>
    </el-alert>
    <el-alert
      v-else-if="itemEditability?.requires_confirmation"
      type="info"
      :closable="false"
      style="margin-bottom: 16px"
      title="订单保存会一次性预检并展示影响目录"
    >
      当前识别到 {{ itemEditability.association_count }} 条关联记录。保存时会列出关联模块，确认后再整批提交；已发生的付款、库存、验收、结算和合同事实不会被覆盖。
    </el-alert>

    <div v-loading="loading">
    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header"><span>订单基本信息</span><el-tag type="info" size="small">订单号/状态/来源只读</el-tag></div>
      </template>
      <el-form :model="form" label-width="100px" inline>
        <el-form-item label="客户" required>
          <el-select
            ref="customerSelectRef"
            v-model="form.customer_id"
            placeholder="选择或输入客户名称"
            filterable
            allow-create
            default-first-option
            :disabled="!canEdit || fromContract"
            style="width: 260px"
            @visible-change="onCustomerVisible"
            @blur="onCustomerBlur"
          >
            <el-option v-for="customer in customerOptions" :key="customer.id" :label="customer.name" :value="customer.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="项目名称" required>
          <el-input v-model="form.project_name" :disabled="!canEdit" style="width: 260px" />
        </el-form-item>
        <el-form-item label="部门/科室">
          <el-input v-model="form.department" :disabled="!canEdit" placeholder="如：宣传部、办公室" style="width: 260px" />
        </el-form-item>
        <el-form-item label="联系人">
          <el-select
            v-model="form.contact_person"
            filterable
            allow-create
            default-first-option
            clearable
            :disabled="!canEdit"
            placeholder="选择联系人或输入"
            style="width: 180px"
            @change="handleContactChange"
            @clear="form.contact_phone = ''"
          >
            <el-option v-for="contact in contactOptions" :key="contact.id" :label="contact.name" :value="contact.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="联系电话">
          <el-input v-model="form.contact_phone" :disabled="!canEdit" placeholder="手机/电话" style="width: 180px" />
        </el-form-item>
        <el-form-item v-if="isCreate" label="下单日期" required>
          <el-date-picker v-model="form.order_date" type="date" value-format="YYYY-MM-DD" :clearable="false" />
        </el-form-item>
        <el-form-item label="交付日期">
          <el-date-picker v-model="form.delivery_deadline" type="date" value-format="YYYY-MM-DD" :disabled="!canEdit" style="width: 180px" />
        </el-form-item>
        <el-form-item label="安装地址">
          <el-input v-model="form.installation_address" :disabled="!canEdit" placeholder="请输入安装地址" style="width: 360px" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" :disabled="!canEdit" placeholder="订单备注" style="width: 360px" />
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never" class="section-card" style="margin-top: 16px">
      <template #header>
        <div class="card-header">
          <span>订单明细</span>
          <div class="toolbar">
            <el-button v-if="canEdit" size="small" @click="downloadTemplate">下载导入模板</el-button>
            <el-upload v-if="canEdit" :show-file-list="false" accept=".xlsx" :http-request="importItems"><el-button size="small">导入明细</el-button></el-upload>
            <el-button v-if="canEdit" size="small" type="primary" plain @click="addGroup">添加分项</el-button>
            <el-button v-if="canEdit" size="small" type="primary" @click="openAddDialog">新增明细</el-button>
          </div>
        </div>
      </template>

      <div class="detail-toolbar">
        <span class="muted">{{ groups.length }} 个分项 · {{ items.length }} 条明细 · 明细合计 ¥{{ localSubtotal.toFixed(2) }}</span>
        <div class="toolbar">
          <el-button size="small" @click="setAllGroupsCollapsed(false)">全部展开</el-button>
          <el-button size="small" @click="setAllGroupsCollapsed(true)">全部收起</el-button>
          <el-button v-if="canEdit" size="small" :disabled="!selectedItems.length" @click="openMoveDialog(selectedItems)">移动已选 {{ selectedItems.length || '' }}</el-button>
        </div>
      </div>
      <el-table
        ref="tableRef"
        :data="displayRows"
        stripe border scrollbar-always-on
        :row-key="(row: DisplayRow) => row.key"
        :row-class-name="rowClassName"
        :row-style="rowStyle"
        :span-method="tableSpanMethod"
        :expand-row-keys="expandedRowKeys"
        @expand-change="onExpandChange"
        @selection-change="onSelectionChange"
      >
        <el-table-column v-if="canEdit" type="selection" width="42" :selectable="(row: DisplayRow) => row.type === 'item'" />
        <el-table-column type="expand" width="42">
          <template #default="{ row }">
            <div v-if="row.type === 'item'" class="item-expanded">
              <el-form label-position="top" class="item-settings">
                <el-form-item label="计价方式">
                  <el-select :model-value="getOrderPricingMode(row.item)" :disabled="!canEdit" @change="(mode: OrderPricingMode) => changePricingMode(row.item, mode)">
                    <el-option label="按数量" value="quantity" /><el-option label="按尺寸计算面积" value="dimensions" /><el-option label="直接填写面积" value="area" />
                  </el-select>
                </el-form-item>
                <el-form-item label="宽">
                  <div class="dimension-cell">
                    <el-input-number v-model="row.item.width" :precision="2" :min="0" :disabled="!canEdit" :controls="false" @change="syncAreaQuantity(row.item)" />
                    <el-select v-model="row.item.width_unit" :disabled="!canEdit" @change="syncAreaQuantity(row.item)"><el-option label="m" value="m" /><el-option label="cm" value="cm" /><el-option label="mm" value="mm" /></el-select>
                  </div>
                </el-form-item>
                <el-form-item label="高">
                  <div class="dimension-cell">
                    <el-input-number v-model="row.item.height" :precision="2" :min="0" :disabled="!canEdit" :controls="false" @change="syncAreaQuantity(row.item)" />
                    <el-select v-model="row.item.height_unit" :disabled="!canEdit" @change="syncAreaQuantity(row.item)"><el-option label="m" value="m" /><el-option label="cm" value="cm" /><el-option label="mm" value="mm" /></el-select>
                  </div>
                </el-form-item>
                <el-form-item label="件数"><el-input-number v-model="row.item.pieces" :precision="0" :min="1" :disabled="!canEdit" :controls="false" @change="syncAreaQuantity(row.item)" /></el-form-item>
                <el-form-item label="其他费（元）"><el-input-number v-model="row.item.other_fee" :min="0" :precision="2" :disabled="!canEdit" :controls="false" /></el-form-item>
                <el-form-item label="样图">
                  <div class="image-cell">
                    <el-image v-if="row.item.image_url" :src="row.item.image_url" :preview-src-list="[row.item.image_url]" fit="cover" class="item-image" />
                    <el-upload v-if="canEdit" :show-file-list="false" :http-request="(option: UploadRequestOptions) => handleImageUpload(option, row.item)" accept=".jpg,.jpeg,.png,.webp" :disabled="saving || uploadingImages.has(rowKeyFor(row.item))"><el-button size="small" :loading="uploadingImages.has(rowKeyFor(row.item))">{{ row.item.image_url ? '替换样图' : '上传样图' }}</el-button></el-upload>
                    <el-button v-if="canEdit && row.item.image_url && !uploadingImages.has(rowKeyFor(row.item))" text type="danger" @click="row.item.image_url = ''">移除</el-button>
                  </div>
                </el-form-item>
                <el-form-item label="备注" class="item-remark"><el-input v-model="row.item.remark" type="textarea" :rows="2" :disabled="!canEdit" /></el-form-item>
              </el-form>
              <div class="calculation-note">{{ orderItemFormula(row.item) }}</div>
              <div v-if="row.item.use_area" class="muted">面积 = 宽 × 高 × 件数（统一换算为平方米），当前 {{ calcArea(row.item).toFixed(2) }}㎡</div>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="canEdit" label="排序" width="46" align="center">
          <template #default="{ row }">
            <span class="row-drag-handle" :title="row.type === 'group-header' ? '拖动整个分项；更多菜单也可上移或下移' : '拖动排序；更多菜单也可移动'" @mousedown="dragStartKey = row.key" @touchstart.passive="dragStartKey = row.key"><el-icon><Rank /></el-icon></span>
          </template>
        </el-table-column>
        <el-table-column label="项目内容" min-width="155">
          <template #default="{ row }">
            <div v-if="row.type === 'group-header'" class="group-header-content">
              <el-button text :aria-expanded="!collapsedGroupIds.has(row.groupId)" :aria-label="`${collapsedGroupIds.has(row.groupId) ? '展开' : '收起'}分项 ${row.groupName}`" @click="toggleGroup(row.groupId)"><el-icon><ArrowRight v-if="collapsedGroupIds.has(row.groupId)" /><ArrowDown v-else /></el-icon></el-button>
              <el-input v-if="canEdit" :model-value="row.groupName" size="small" placeholder="分项名称" @focus="selectInput" @input="(value: string) => renameGroup(row.groupId, value)" />
              <strong v-else>{{ row.groupName || '未命名分项' }}</strong>
              <span class="group-summary">{{ groupSummary(row.groupId).count }} 条明细 · ¥{{ groupSummary(row.groupId).total.toFixed(2) }}</span>
            </div>
            <el-input v-else v-model="row.item.item_name" :disabled="!canEdit" size="small" placeholder="项目内容" />
          </template>
        </el-table-column>
        <el-table-column label="产品/材质/工艺" min-width="155">
          <template #default="{ row }"><el-input v-if="row.type === 'item'" v-model="row.item.material_process" :disabled="!canEdit" size="small" placeholder="选择产品/材质/工艺" clearable @click="openProductPicker(row.item)" @clear="clearProduct(row.item)" /></template>
        </el-table-column>
        <el-table-column label="规格 / 计价" min-width="125">
          <template #default="{ row }"><el-button v-if="row.type === 'item'" text class="spec-button" @click="toggleItemDetails(row)">{{ formatOrderItemSpec(row.item) }}<br />{{ pricingModeLabel(getOrderPricingMode(row.item)) }}</el-button></template>
        </el-table-column>
        <el-table-column label="数量" width="86">
          <template #default="{ row }"><el-input-number v-if="row.type === 'item'" v-model="row.item.quantity" :precision="2" :min="0.01" :disabled="!canEdit || row.item.use_area" size="small" :controls="false" /></template>
        </el-table-column>
        <el-table-column label="单位" width="76">
          <template #default="{ row }"><el-autocomplete v-if="row.type === 'item'" v-model="row.item.unit" :disabled="!canEdit || getOrderPricingMode(row.item) !== 'quantity'" size="small" :fetch-suggestions="(query: string, callback: (options: Array<{ value: string; disabled?: boolean }>) => void) => queryUnits(query, callback, row.item.unit)" placeholder="单位" :trigger-on-focus="true" @blur="addRecentUnit(row.item.unit || '')" /></template>
        </el-table-column>
        <el-table-column label="单价" width="96">
          <template #default="{ row }"><el-input-number v-if="row.type === 'item'" v-model="row.item.unit_price" :precision="2" :min="0" :disabled="!canEdit" size="small" :controls="false" /></template>
        </el-table-column>
        <el-table-column label="小计" width="116" align="right" fixed="right">
          <template #default="{ row }"><template v-if="row.type === 'item'"><strong>¥{{ calcItemSubtotal(row.item).toFixed(2) }}</strong><div v-if="row.item.other_fee" class="muted">含其他费 ¥{{ row.item.other_fee.toFixed(2) }}</div></template></template>
        </el-table-column>
        <el-table-column v-if="canEdit" label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button v-if="row.type === 'group-header'" text type="primary" size="small" @click="addItem(row.groupId, row.groupName)">添加本分项明细</el-button>
              <el-button v-else text type="primary" size="small" @click="copyItem(row.item)">复制</el-button>
              <el-dropdown trigger="click" @command="(command: string) => handleRowCommand(command, row)">
                <el-button text size="small" aria-label="更多明细操作">更多<el-icon><ArrowDown /></el-icon></el-button>
                <template #dropdown><el-dropdown-menu>
                  <el-dropdown-item command="up">上移</el-dropdown-item><el-dropdown-item command="down">下移</el-dropdown-item>
                  <template v-if="row.type === 'item'"><el-dropdown-item command="insert">在下方插入</el-dropdown-item><el-dropdown-item command="move">移动到分项</el-dropdown-item><el-dropdown-item command="delete" divided>删除明细</el-dropdown-item></template>
                  <template v-else><el-dropdown-item command="ungroup" divided>取消分项，保留明细</el-dropdown-item><el-dropdown-item command="delete">删除分项及明细</el-dropdown-item></template>
                </el-dropdown-menu></template>
              </el-dropdown>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card shadow="never" class="section-card summary-card">
      <el-row :gutter="20">
        <el-col :span="14">
          <el-alert v-if="!isCreate" type="info" :closable="false" title="保存前请填写变更原因">
            明细删除会以作废方式留痕；保存后的订单头、明细、分组和关联刷新结果属于同一变更批次。
          </el-alert>
          <el-input
            v-if="!isCreate"
            v-model="reason"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
            :disabled="!canEdit"
            placeholder="例如：客户确认调整门头尺寸和运输费用"
            style="margin-top: 12px"
          />
        </el-col>
        <el-col :span="10">
          <div class="summary-item"><span>明细合计：</span><strong>¥ {{ localSubtotal.toFixed(2) }}</strong></div>
          <div class="summary-item"><label for="order-discount">优惠金额：</label><el-input-number id="order-discount" v-model="form.discount_amount" :min="0" :max="localSubtotal" :precision="2" :disabled="!canEdit" /></div>
          <div class="summary-item"><label for="order-tax">税率（%）：</label><el-input-number id="order-tax" v-model="form.tax_rate" :min="0" :max="100" :precision="2" :disabled="!canEdit" /></div>
          <div class="summary-item"><span>税额：</span><strong>¥ {{ localTax.toFixed(2) }}</strong></div>
          <div class="summary-item"><span>已收金额：</span><strong>¥ {{ (order?.paid_amount || 0).toFixed(2) }}</strong></div>
          <div class="summary-item"><span>未收金额：</span><strong>¥ {{ localUnpaid.toFixed(2) }}</strong></div>
          <div v-if="localOverpaid > 0" class="summary-item"><span>超收/待退：</span><strong>¥ {{ localOverpaid.toFixed(2) }}</strong></div>
          <div class="summary-item"><span>成本金额：</span><strong>¥ {{ (order?.cost_amount || 0).toFixed(2) }}</strong></div>
          <div class="summary-item total"><span>订单总计：</span><strong>¥ {{ localTotal.toFixed(2) }}</strong></div>
          <div class="amount-words">大写金额：{{ toChineseAmount(localTotal) }}</div>
        </el-col>
      </el-row>
    </el-card>

    <el-dialog v-model="itemTargetDialogVisible" :title="itemTargetAction === 'add' ? '新增明细' : `移动 ${moveTargets.length} 条明细`" width="440px">
      <el-form label-position="top"><el-form-item label="所属分项"><el-select v-model="targetGroupId" style="width: 100%"><el-option label="未分项明细" value="" /><el-option v-for="group in groups" :key="group.groupId" :value="group.groupId" :label="group.groupName || '未命名分项'" /></el-select></el-form-item></el-form>
      <template #footer><el-button @click="itemTargetDialogVisible = false">取消</el-button><el-button type="primary" @click="confirmItemTarget">确认</el-button></template>
    </el-dialog>
    <el-dialog v-model="deleteGroupDialogVisible" title="删除分项及明细" width="min(900px, 94vw)" :close-on-click-modal="false">
      <div v-loading="deleteGroupChecking">
        <el-alert type="warning" :closable="false" :title="`将删除分项“${deleteGroupTarget?.groupName || '未命名分项'}”及 ${deleteGroupItems.length} 条明细，合计 ¥${deleteGroupTotal.toFixed(2)}`" description="确认后先从当前编辑草稿移除，保存订单时作废并处理关联。已发生的付款、验收等事实保留核对。" />
        <el-table :data="deleteGroupItems" size="small" max-height="200"><el-table-column prop="item_name" label="明细" /><el-table-column prop="quantity" label="数量" width="90" /><el-table-column label="小计" width="130"><template #default="{ row }">¥{{ calcQuoteLineSubtotal(row).toFixed(2) }}</template></el-table-column></el-table>
        <p class="muted">保存影响目录（包含当前草稿中的其他修改）</p>
        <el-alert v-if="deleteGroupError" type="error" :closable="false" :title="deleteGroupError" />
        <el-table v-if="deleteGroupImpact?.association_catalog.length" :data="deleteGroupImpact.association_catalog" size="small" max-height="240"><el-table-column prop="label" label="关联模块" width="130" /><el-table-column label="编号"><template #default="{ row }">{{ row.record_no || row.record_id }}</template></el-table-column><el-table-column label="处理方式"><template #default="{ row }">{{ relationActionLabel(row.action) }}</template></el-table-column></el-table>
        <p v-else-if="!deleteGroupChecking && !deleteGroupError" class="muted">{{ isCreate ? '新订单明细尚无关联业务' : '本次预检未识别到关联记录' }}</p>
        <el-alert v-if="deleteGroupImpact?.auto_recycle" type="warning" :closable="false" title="这是订单的全部有效明细，保存后订单将移入回收站。" />
      </div>
      <template #footer><el-button @click="deleteGroupDialogVisible = false">取消</el-button><el-button type="danger" :disabled="deleteGroupChecking || Boolean(deleteGroupError) || Boolean(deleteGroupImpact && !deleteGroupImpact.can_apply)" @click="confirmDeleteGroup">确认从草稿删除</el-button></template>
    </el-dialog>

    <el-dialog
      v-model="impactDialogVisible"
      title="确认修改并刷新关联数据"
      width="1080px"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <template v-if="preview">
        <el-alert :type="preview.auto_recycle || preview.requires_high_risk_ack ? 'warning' : 'info'" :closable="false" style="margin-bottom: 14px">
          <template #title>{{ preview.auto_recycle ? '确认删除全部明细并移入回收站' : mutationDecisionLabel(preview.decision) }}</template>
          本次保存将一次性应用 {{ preview.diff.added }} 条新增、{{ preview.diff.updated }} 条修改、{{ preview.diff.deleted }} 条作废，以及 {{ preview.diff.header_changed }} 个订单头字段变更。
          <span v-if="preview.auto_recycle">删除后订单将没有有效明细，系统会将订单移入回收站；设计、制作、安装任务的当前明细关联会一并移除，任务进度按剩余明细重新计算。</span>
        </el-alert>

        <el-descriptions :column="3" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="订单总额">¥{{ preview.before.total_amount.toFixed(2) }} → ¥{{ preview.after.total_amount.toFixed(2) }}</el-descriptions-item>
          <el-descriptions-item label="订单已收">¥{{ preview.before.paid_amount.toFixed(2) }} → ¥{{ preview.after.paid_amount.toFixed(2) }}</el-descriptions-item>
          <el-descriptions-item label="未收金额">¥{{ preview.after.unpaid_amount.toFixed(2) }}</el-descriptions-item>
          <el-descriptions-item v-if="preview.after.overpaid_amount" label="超收/待退">¥{{ preview.after.overpaid_amount.toFixed(2) }}</el-descriptions-item>
          <el-descriptions-item label="成本">¥{{ preview.after.cost_amount.toFixed(2) }}</el-descriptions-item>
          <el-descriptions-item label="毛利">¥{{ preview.after.gross_profit.toFixed(2) }}</el-descriptions-item>
          <el-descriptions-item label="金额差额"><span :class="preview.delta >= 0 ? 'amount-up' : 'amount-down'">¥{{ preview.delta.toFixed(2) }}</span></el-descriptions-item>
        </el-descriptions>

        <template v-if="preview.bank_receipt_impacts?.length">
          <div class="impact-section-title">台账收款处理</div>
          <el-table :data="preview.bank_receipt_impacts" border size="small" max-height="220">
            <el-table-column prop="payment_no" label="收款编号" min-width="150" />
            <el-table-column prop="contract_no" label="关联合同" min-width="135" />
            <el-table-column label="到账金额" width="115" align="right">
              <template #default="{ row }">{{ row.payment_amount == null ? '—' : formatMoney(Number(row.payment_amount)) }}</template>
            </el-table-column>
            <el-table-column label="本单已分配" width="115" align="right">
              <template #default="{ row }">{{ row.order_amount == null ? '—' : formatMoney(Number(row.order_amount)) }}</template>
            </el-table-column>
            <el-table-column label="保存后处理" min-width="230">
              <template #default="{ row }">
                <span v-if="row.action === 'unlink'">取消关联，流水恢复待关联</span>
                <span v-else-if="row.action === 'return_to_contract'">撤回本单金额，转入合同待分配</span>
                <span v-else>收款待财务核对。{{ row.reason }}</span>
              </template>
            </el-table-column>
          </el-table>
        </template>

        <div v-if="preview.header_diff.length" class="impact-section-title">订单头字段变更</div>
        <el-table v-if="preview.header_diff.length" :data="preview.header_diff" border size="small" style="margin-bottom: 12px">
          <el-table-column prop="field" label="字段" width="160" />
          <el-table-column label="变更前" min-width="230"><template #default="{ row }">{{ displayValue(row.before) }}</template></el-table-column>
          <el-table-column label="变更后" min-width="230"><template #default="{ row }">{{ displayValue(row.after) }}</template></el-table-column>
        </el-table>

        <div v-if="preview.item_diffs.length" class="impact-section-title">明细差异</div>
        <el-table v-if="preview.item_diffs.length" :data="preview.item_diffs" border stripe size="small" max-height="230" style="margin-bottom: 12px">
          <el-table-column label="操作" width="75"><template #default="{ row }">{{ mutationOperationLabel(row.operation) }}</template></el-table-column>
          <el-table-column prop="item_name" label="项目内容" min-width="180" />
          <el-table-column label="变更字段" min-width="240"><template #default="{ row }">{{ row.changed_fields.map(fieldLabel).join('、') || '-' }}</template></el-table-column>
          <el-table-column label="变更后小计" width="130"><template #default="{ row }">{{ amountFromDiff(row.after) }}</template></el-table-column>
        </el-table>

        <div class="impact-section-title">关联目录（{{ preview.association_catalog.length }} 条）</div>
        <el-table v-if="preview.association_catalog.length" :data="preview.association_catalog" border stripe size="small" max-height="300">
          <el-table-column prop="label" label="关联模块" width="130" />
          <el-table-column label="记录编号" min-width="150"><template #default="{ row }">{{ row.record_no || row.record_id }}</template></el-table-column>
          <el-table-column label="关联方式" width="95"><template #default="{ row }">{{ relationTypeLabel(row.relation_type) }}</template></el-table-column>
          <el-table-column label="状态" width="105"><template #default="{ row }">{{ relationStatusLabel(row.status) }}</template></el-table-column>
          <el-table-column label="处理动作" min-width="190"><template #default="{ row }">{{ relationActionLabel(row.action) }}</template></el-table-column>
          <el-table-column label="风险" width="70"><template #default="{ row }"><el-tag :type="riskTagType(row.risk)" size="small">{{ riskLabel(row.risk) }}</el-tag></template></el-table-column>
          <el-table-column label="摘要" min-width="250"><template #default="{ row }">{{ row.note || '-' }}</template></el-table-column>
        </el-table>
        <el-empty v-else description="本次没有可识别的关联记录" :image-size="60" />

        <el-checkbox v-if="preview.requires_high_risk_ack" v-model="highRiskAcknowledged" style="margin-top: 14px">
          我已阅读上述高风险关联项，确认提交本次订单修改，并接受系统生成的差异/待复核项。
        </el-checkbox>
      </template>
      <template #footer>
        <el-button @click="cancelImpactConfirmation">返回修改</el-button>
        <el-button type="primary" :loading="saving" :disabled="Boolean(preview?.requires_high_risk_ack && !highRiskAcknowledged)" @click="confirmImpactAndApply">
          {{ preview?.auto_recycle ? '确认删除并移入回收站' : '确认修改并刷新关联数据' }}
        </el-button>
      </template>
    </el-dialog>

    </div>
    <ProductPickerDialog v-model="productPickerVisible" :customer-id="form.customer_id" @selected="onProductPicked" @updated="onProductUpdated" />
  </div>
</template>

<script setup lang="ts">
const orderFieldLabels: Record<string, string> = {
  item_name: '项目内容', product_name: '产品', material_process: '材质/工艺', specification: '规格',
  length: '长度', width: '宽度', height: '高度', length_unit: '长度单位', width_unit: '宽度单位', height_unit: '高度单位',
  quantity: '数量', unit: '单位', unit_price: '单价', subtotal_amount: '小计', area: '面积',
  pieces: '件数', remark: '备注', image_url: '样图', group_id: '所属分项', group_name: '分项名称',
  pricing_mode: '计价方式', sort_order: '排序', cost_amount: '成本',
}
function fieldLabel(field: string) { return orderFieldLabels[field] || field }

import { computed, nextTick, onBeforeMount, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import Sortable from 'sortablejs'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type UploadRequestOptions } from 'element-plus'
import { getCustomers, getCustomer } from '@/api/customers'
import { getContract, linkOrdersToContract } from '@/api/contracts'
import { changeOrderStatus, createOrder, getOrder, getOrderItemEditability, previewOrderEdit, saveOrderEdit, previewOrderImport } from '@/api/orders'
import { apiClient, get } from '@/api/index'
import { useAuthStore } from '@/stores/auth'
import { newRequestId } from '@/utils/requestId'
import { formatMoney } from '@/utils/format'
import { uploadAttachment } from '@/api/tasks'
import ProductPickerDialog from '@/components/ProductPickerDialog.vue'
import { applyProductMaterialProcess, formatProductMaterialProcess } from '@/utils/productMaterialProcess'
import { createQuoteGroupDragVisual, type QuoteGroupDragVisual } from '@/utils/quoteGroupDragVisual'
import { createQuoteGroupColorRegistry } from '@/utils/quoteGroupColors'
import { calcQuoteLineArea, calcQuoteLineSubtotal, migrateLegacyQuoteDimensions, syncQuoteLineAreaQuantity } from '@/utils/quoteLineCalculation'
import { applyQuoteDisplayOrder, getQuoteDropSuccessorKey, getQuoteGroupBlock, isDuplicateQuoteGroupName, reorderQuoteDisplayRows, type QuoteDisplayRow } from '@/utils/quoteItemOrdering'
import { buildOrderBatchItemDiff, buildOrderGroupPayload, cloneOrderItemDraft, serializeOrderItemDraft, type OrderEditorEmptyGroup } from '@/utils/orderEditorDraft'
import { buildOrderDisplayRows, buildOrderItemSections, formatOrderItemSpec, getOrderPricingMode, normalizeOrderItemGroups, orderItemFormula, withOrderPricingMode, type OrderPricingMode } from '@/utils/orderItemPresentation'
import type { ContactResponse, CustomerResponse, OrderDetailResponse, OrderEditImpactResponse, OrderItemEditabilityResponse, OrderItemResponse, ProductResponse } from '@/types/api'

const route = useRoute()
const router = useRouter()
const orderId = computed(() => String(route.params.id || ''))
const isCreate = computed(() => !orderId.value)
const auth = useAuthStore()
const framework = ref<{id:string; customer:string; number:string}>()
const fromContract = computed(() => isCreate.value && !!route.query.framework)
const creationRequestId = newRequestId()
const order = ref<OrderDetailResponse | null>(null)
const itemEditability = ref<OrderItemEditabilityResponse | null>(null)
const loading = ref(false)
const saving = ref(false)
const uploadingImages = ref(new Set<string>())
const customerOptions = ref<CustomerResponse[]>([])
const contactOptions = ref<ContactResponse[]>([])
const customerSelectRef = ref()
const tableRef = ref()
const items = ref<OrderItemResponse[]>([])
const originalItems = ref<OrderItemResponse[]>([])
const groups = ref<OrderEditorEmptyGroup[]>([])
const originalGroups = ref<OrderEditorEmptyGroup[]>([])
const collapsedGroupIds = ref(new Set<string>())
const expandedRowKeys = ref<string[]>([])
const selectedItems = ref<OrderItemResponse[]>([])
const itemTargetDialogVisible = ref(false)
const itemTargetAction = ref<'add' | 'move'>('add')
const targetGroupId = ref('')
const moveTargets = ref<OrderItemResponse[]>([])
const deleteGroupDialogVisible = ref(false)
const deleteGroupChecking = ref(false)
const deleteGroupTarget = ref<OrderEditorEmptyGroup | null>(null)
const deleteGroupImpact = ref<OrderEditImpactResponse | null>(null)
const deleteGroupError = ref('')
const deleteGroupItems = computed(() => items.value.filter(item => item.group_id === deleteGroupTarget.value?.groupId))
const deleteGroupTotal = computed(() => deleteGroupItems.value.reduce((sum, item) => sum + calcQuoteLineSubtotal(item), 0))
const pricingMemory = new WeakMap<OrderItemResponse, Partial<Record<OrderPricingMode, { quantity: number; unit: string }>>>()
const reason = ref('')
const dirty = ref(false)
const isLoaded = ref(false)
const impactDialogVisible = ref(false)
const highRiskAcknowledged = ref(false)
const preview = ref<OrderEditImpactResponse | null>(null)
const pendingPayload = ref<ReturnType<typeof buildPayload> | null>(null)
const productPickerVisible = ref(false)
const pendingPickerItem = ref<OrderItemResponse | null>(null)
const groupColors = createQuoteGroupColorRegistry()
const dragStartKey = ref<string | null>(null)
let sortable: Sortable | null = null
let dragDropSuccessorKey: string | null = null
let groupDragVisual: QuoteGroupDragVisual | null = null
let groupDragSourceKeys = new Set<string>()
let itemKeySeq = 0
const itemKeyMap = new WeakMap<OrderItemResponse, string>()
let cleanSnapshot = ''

const form = reactive({
  order_date: new Date().toLocaleDateString('sv-SE'),
  discount_amount: 0,
  tax_rate: 0,
  customer_id: '',
  project_name: '',
  department: '',
  contact_person: '',
  contact_phone: '',
  delivery_deadline: '',
  installation_address: '',
  remark: '',
})

const canEdit = computed(() => auth.canAll(['order:read', 'order:view_price', 'order_item:view_price', isCreate.value ? 'order:create' : 'order:update']) && (isCreate.value || itemEditability.value?.can_edit_items === true))
const localSubtotal = computed(() => Math.round(items.value.reduce((sum, item) => sum + calcQuoteLineSubtotal(item), 0) * 100) / 100)
const localTax = computed(() => Math.round(Math.max(0, localSubtotal.value - form.discount_amount) * form.tax_rate) / 100)
const localTotal = computed(() => Math.round((localSubtotal.value - form.discount_amount + localTax.value) * 100) / 100)
const localOverpaid = computed(() => Math.max(0, (order.value?.paid_amount || 0) - localTotal.value))
const localUnpaid = computed(() => Math.max(0, localTotal.value - (order.value?.paid_amount || 0)))

type DisplayRow = QuoteDisplayRow<OrderItemResponse>

function rowKeyFor(item: OrderItemResponse): string {
  let key = itemKeyMap.get(item)
  if (!key) {
    key = `order-item-${itemKeySeq++}`
    itemKeyMap.set(item, key)
  }
  return key
}

function newItem(groupId?: string, groupName?: string): OrderItemResponse {
  return {
    id: '',
    item_name: '',
    product_id: undefined,
    material_id: undefined,
    process_id: undefined,
    length: undefined,
    length_unit: 'm',
    width: undefined,
    width_unit: 'm',
    height: undefined,
    height_unit: 'm',
    quantity: 1,
    unit: '',
    use_area: false,
    quantity_mode: 'piece',
    pieces: 1,
    unit_price: 0,
    process_fee: 0,
    installation_fee: 0,
    design_fee: 0,
    transport_fee: 0,
    other_fee: 0,
    subtotal_amount: 0,
    remark: '',
    image_url: '',
    sort_order: items.value.length,
    group_id: groupId,
    group_name: groupName,
    material_process: '',
  }
}

function snapshotValue() {
  return JSON.stringify({
    form: { ...form },
    reason: reason.value,
    items: items.value.map(item => ({ ...serializeOrderItemDraft(item), subtotal_amount: calcQuoteLineSubtotal(item) })),
    groups: groups.value,
  })
}

function captureCleanSnapshot() {
  cleanSnapshot = snapshotValue()
  isLoaded.value = true
  dirty.value = false
}

function hasUnsavedChanges() {
  return isLoaded.value && snapshotValue() !== cleanSnapshot
}

watch([form, items, groups, reason], () => { dirty.value = hasUnsavedChanges() }, { deep: true })

onBeforeRouteLeave((_to, _from, next) => {
  if (!dirty.value) return next()
  ElMessageBox.confirm('您有未保存的修改，确定要离开吗？离开后修改将丢失。', '未保存的修改', {
    confirmButtonText: '离开', cancelButtonText: '取消', type: 'warning',
  }).then(() => next()).catch(() => next(false))
})

function handleBeforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}

onBeforeMount(() => window.addEventListener('beforeunload', handleBeforeUnload))
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', handleBeforeUnload)
  sortable?.destroy()
  sortable = null
  document.removeEventListener('dragover', handleDragPointer, true)
  document.removeEventListener('touchmove', handleDragPointer, true)
  groupDragVisual?.dispose()
  groupDragVisual = null
})

function displayRowsFor(itemsToDisplay = items.value): DisplayRow[] {
  return buildOrderDisplayRows(itemsToDisplay, groups.value, rowKeyFor, calcQuoteLineSubtotal, groupColors.colorFor)
}

const fullRows = computed(() => displayRowsFor())
const displayRows = computed(() => fullRows.value.filter(row => row.type === 'group-header' || (row.type === 'item' && !collapsedGroupIds.value.has(row.groupId))))
const sortableStructure = computed(() => displayRows.value.map(row => row.key).join('|'))

function rowClassName({ row, rowIndex }: { row: DisplayRow; rowIndex: number }) {
  const classes: string[] = [`rk-${row.key}`]
  if (row.colorIndex > 0) classes.push('quote-group-row')
  if (row.type === 'group-header') classes.push('group-header-row')
  if (row.type === 'group-header' && rowIndex > 0) classes.push('group-card-gap')
  return classes.join(' ')
}

function rowStyle({ row }: { row: DisplayRow }) {
  return row.colorIndex > 0 ? { '--ad-g': `var(--ad-group-${row.colorIndex})` } : undefined
}

function initSortable() {
  const tbody = tableRef.value?.$el?.querySelector('.el-table__body-wrapper tbody') as HTMLElement | null
  if (sortable) sortable.destroy()
  sortable = null
  if (!tbody || !canEdit.value) return
  sortable = Sortable.create(tbody, {
    handle: '.row-drag-handle, .group-header-drag',
    animation: 150,
    ghostClass: 'ad-drag-ghost',
    chosenClass: 'ad-drag-chosen',
    dragClass: 'ad-drag-dragging',
    fallbackClass: 'ad-drag-fallback',
    setData(dataTransfer, draggedElement) {
      dataTransfer.setData('Text', draggedElement.textContent ?? '')
      if (!dragStartKey.value?.startsWith('gh-')) return
      const blank = document.createElement('canvas')
      blank.width = blank.height = 0
      dataTransfer.setDragImage(blank, 0, 0)
    },
    onStart: handleDragStart,
    onMove: handleDragMove,
    onEnd: handleDragEnd,
  })
}

function handleDragStart(evt: Sortable.SortableEvent) {
  const key = dragStartKey.value || rowKeyFromElement(evt.item) || displayRows.value[evt.oldIndex ?? 0]?.key
  const dragged = key ? fullRows.value.find(row => row.key === key) : undefined
  if (!dragged || dragged.type === 'group-total') return

  dragStartKey.value = key
  dragDropSuccessorKey = key
  document.addEventListener('dragover', handleDragPointer, true)
  document.addEventListener('touchmove', handleDragPointer, { capture: true, passive: true })
  if (dragged.type !== 'group-header') return

  const rows = fullRows.value
  const headerIndex = rows.indexOf(dragged)
  const block = getQuoteGroupBlock(rows, headerIndex)
  const tbody = tableRef.value?.$el?.querySelector('.el-table__body-wrapper tbody') as HTMLElement | null
  groupDragSourceKeys = new Set(block.map(row => row.key))
  const originalEvent = (evt as { originalEvent?: MouseEvent | TouchEvent }).originalEvent
  const point = dragPoint(originalEvent)
  groupDragVisual = createQuoteGroupDragVisual({
    colorIndex: dragged.colorIndex,
    sourceElements: block
      .map(row => tbody?.querySelector(`.rk-${CSS.escape(row.key)}`) as HTMLElement | null)
      .filter((element): element is HTMLElement => Boolean(element)),
    rows: block.map((row, index) => {
      if (row.type === 'group-header') return { type: row.type, label: `⠿ 分项名称：${row.groupName}` }
      if (row.type === 'group-total') return { type: row.type, label: `分项合计：¥ ${row.total.toFixed(2)}` }
      return {
        type: row.type,
        label: `${index}. ${row.item.item_name?.trim() || '未填写项目内容'}`,
        amount: `¥ ${calcItemSubtotal(row.item).toFixed(2)}`,
      }
    }),
    clientX: point.x,
    clientY: point.y,
  })
}

function handleDragPointer(event: Event) {
  const draggedKey = dragStartKey.value
  if (!draggedKey) return
  const point = dragPoint(event)
  groupDragVisual?.move(point.x, point.y)
  const tbody = tableRef.value?.$el?.querySelector('.el-table__body-wrapper tbody') as HTMLElement | null
  if (!tbody || point.y >= tbody.getBoundingClientRect().bottom) {
    dragDropSuccessorKey = null
    showGroupDropIndicator(null)
    return
  }
  const target = document.elementFromPoint(point.x, point.y)?.closest('tr') as HTMLElement | null
  if (!target || !tbody.contains(target)) return
  const targetKey = rowKeyFromElement(target)
  if (!targetKey) return
  const rect = target.getBoundingClientRect()
  dragDropSuccessorKey = getQuoteDropSuccessorKey(fullRows.value, draggedKey, targetKey, point.y >= rect.top + rect.height / 2)
  showGroupDropIndicator(dragDropSuccessorKey)
}

function handleDragMove(_evt: Sortable.MoveEvent, originalEvent: Event) {
  handleDragPointer(originalEvent)
  return false
}

function showGroupDropIndicator(successorKey: string | null) {
  if (!groupDragSourceKeys.size || (successorKey && groupDragSourceKeys.has(successorKey))) {
    groupDragVisual?.showBoundary(null)
    return
  }
  const tbody = tableRef.value?.$el?.querySelector('.el-table__body-wrapper tbody') as HTMLElement | null
  if (!tbody) return
  if (successorKey) {
    groupDragVisual?.showBoundary(tbody.querySelector(`.rk-${CSS.escape(successorKey)}`), 'before')
    return
  }
  const lastTarget = [...fullRows.value].reverse().find(row => !groupDragSourceKeys.has(row.key))
  if (lastTarget) groupDragVisual?.showBoundary(tbody.querySelector(`.rk-${CSS.escape(lastTarget.key)}`), 'after')
}

function cleanupDrag() {
  document.removeEventListener('dragover', handleDragPointer, true)
  document.removeEventListener('touchmove', handleDragPointer, true)
  dragStartKey.value = null
  groupDragVisual?.dispose()
  groupDragVisual = null
  groupDragSourceKeys.clear()
  dragDropSuccessorKey = null
}

function handleDragEnd(evt: Sortable.SortableEvent) {
  const draggedKey = dragStartKey.value || (evt.oldIndex == null ? '' : displayRows.value[evt.oldIndex]?.key)
  const successorKey = dragDropSuccessorKey
  cleanupDrag()
  if (!draggedKey) return

  const rows = fullRows.value
  const nextRows = reorderQuoteDisplayRows(rows, draggedKey, successorKey)
  if (nextRows === rows) return

  applyDisplayRows(nextRows)
}

function rowKeyFromElement(element: HTMLElement): string {
  return String(element.className || '').split(/\s+/).find(value => value.startsWith('rk-'))?.slice(3) || ''
}

function dragPoint(event?: Event): { x: number; y: number } {
  if (!event) return { x: 0, y: 0 }
  const point = event as MouseEvent | TouchEvent
  const touch = 'touches' in point ? (point.touches[0] ?? point.changedTouches[0]) : undefined
  return {
    x: touch?.clientX ?? ('clientX' in point ? point.clientX : 0),
    y: touch?.clientY ?? ('clientY' in point ? point.clientY : 0),
  }
}

watch([sortableStructure, canEdit], () => nextTick(initSortable))

function selectInput(event: FocusEvent) { (event.target as HTMLInputElement).select() }

function tableSpanMethod({ row, columnIndex }: { row: DisplayRow; columnIndex: number }) {
  if (row.type !== 'group-header') return { rowspan: 1, colspan: 1 }
  const titleIndex = canEdit.value ? 3 : 1
  // Keep sorting and actions separate from the merged section heading.
  const end = canEdit.value ? 10 : 8
  if (columnIndex === titleIndex) return { rowspan: 1, colspan: end - titleIndex }
  if (columnIndex > titleIndex && columnIndex < end) return { rowspan: 0, colspan: 0 }
  return { rowspan: 1, colspan: 1 }
}
function groupSummary(groupId: string) {
  const members = items.value.filter(item => item.group_id === groupId)
  return { count: members.length, total: members.reduce((sum, item) => sum + calcQuoteLineSubtotal(item), 0) }
}
function toggleGroup(groupId: string) {
  const next = new Set(collapsedGroupIds.value)
  if (next.has(groupId)) next.delete(groupId); else next.add(groupId)
  collapsedGroupIds.value = next
}
function setAllGroupsCollapsed(collapsed: boolean) { collapsedGroupIds.value = new Set(collapsed ? groups.value.map(group => group.groupId) : []) }
function onExpandChange(_row: DisplayRow, expanded: DisplayRow[]) { expandedRowKeys.value = expanded.filter(row => row.type === 'item').map(row => row.key) }
function toggleItemDetails(row: DisplayRow) { tableRef.value?.toggleRowExpansion(row) }
function onSelectionChange(rows: DisplayRow[]) { selectedItems.value = rows.filter(row => row.type === 'item').map(row => row.item) }
function reindexItems() { items.value.forEach((item, index) => { item.sort_order = index }) }
function applyDisplayRows(rows: DisplayRow[]) {
  groups.value = rows.filter(row => row.type === 'group-header').map(row => ({ groupId: row.groupId, groupName: row.groupName }))
  items.value = applyQuoteDisplayOrder(rows)
  reindexItems()
}
function addItem(groupId?: string, groupName?: string, after?: OrderItemResponse) {
  if (!canEdit.value) return
  const item = newItem(groupId, groupName)
  const last = after ? items.value.indexOf(after) : groupId ? items.value.map(current => current.group_id).lastIndexOf(groupId) : items.value.length - 1
  items.value.splice(last < 0 ? items.value.length : last + 1, 0, item)
  reindexItems()
  collapsedGroupIds.value.delete(groupId || '')
}
function openAddDialog() { itemTargetAction.value = 'add'; targetGroupId.value = ''; itemTargetDialogVisible.value = true }
function openMoveDialog(targets: OrderItemResponse[]) { itemTargetAction.value = 'move'; moveTargets.value = [...targets]; targetGroupId.value = targets[0]?.group_id || ''; itemTargetDialogVisible.value = true }
function confirmItemTarget() {
  if (!canEdit.value) return
  const group = groups.value.find(group => group.groupId === targetGroupId.value)
  if (itemTargetAction.value === 'add') addItem(group?.groupId, group?.groupName || undefined)
  else {
    const moved = items.value.filter(item => moveTargets.value.includes(item))
    items.value = items.value.filter(item => !moved.includes(item))
    moved.forEach(item => { item.group_id = group?.groupId; item.group_name = group?.groupName || undefined })
    const last = group ? items.value.map(item => item.group_id).lastIndexOf(group.groupId) : items.value.length - 1
    items.value.splice(last < 0 ? items.value.length : last + 1, 0, ...moved)
    reindexItems()
    tableRef.value?.clearSelection()
  }
  collapsedGroupIds.value.delete(targetGroupId.value)
  itemTargetDialogVisible.value = false
}
function copyItem(source: OrderItemResponse) {
  if (!canEdit.value) return
  const copy = cloneOrderItemDraft(source)
  items.value.splice(items.value.indexOf(source) + 1, 0, copy)
  reindexItems()
  ElMessage.success('已复制为新明细，任务、进度和财务关联不会复制')
}
function addGroup() {
  const used = new Set(groups.value.map(group => group.groupName))
  let index = 1
  while (used.has(`分项${index}`)) index++
  groups.value.push({ groupId: `order-group-${newRequestId()}`, groupName: `分项${index}` })
}
function cancelGroup(groupId: string) {
  if (!canEdit.value) return
  items.value.forEach(item => { if (item.group_id === groupId) { item.group_id = undefined; item.group_name = undefined } })
  groups.value = groups.value.filter(group => group.groupId !== groupId)
}
async function requestDeleteGroup(groupId: string) {
  deleteGroupTarget.value = groups.value.find(group => group.groupId === groupId) || null
  deleteGroupImpact.value = null
  deleteGroupError.value = ''
  deleteGroupDialogVisible.value = true
  if (isCreate.value) return
  deleteGroupChecking.value = true
  try {
    const payload = buildPayload()
    const remaining = items.value.filter(item => item.group_id !== groupId)
    const remainingGroups = groups.value.filter(group => group.groupId !== groupId)
    const impact = await previewOrderEdit(orderId.value, { ...payload, reason: reason.value.trim() || '预览删除分项及明细', items: remaining.map((item, index) => serializeOrderItemDraft(item, index)), groups: buildOrderGroupPayload(remaining, [], remainingGroups) })
    deleteGroupImpact.value = impact
    if (!impact.can_apply) deleteGroupError.value = impact.lock_reasons.map(reason => reason.message).join('；') || '当前分项不可删除'
  } catch (error: unknown) { deleteGroupError.value = error instanceof Error ? error.message : '影响预检失败，请重试' }
  finally { deleteGroupChecking.value = false }
}
function confirmDeleteGroup() {
  if (!canEdit.value || deleteGroupChecking.value || deleteGroupError.value || !deleteGroupTarget.value) return
  const id = deleteGroupTarget.value.groupId
  items.value = items.value.filter(item => item.group_id !== id)
  groups.value = groups.value.filter(group => group.groupId !== id)
  reindexItems()
  deleteGroupDialogVisible.value = false
}
function removeItem(item: OrderItemResponse) {
  if (!canEdit.value) return
  items.value = items.value.filter(current => current !== item)
  reindexItems()
}
function renameGroup(groupId: string, name: string) {
  if (!canEdit.value) return
  const newName = name.trim()
  if (isDuplicateQuoteGroupName(items.value, groupId, newName) || groups.value.some(group => group.groupId !== groupId && group.groupName === newName && newName)) {
    ElMessage.warning('请使用不同的分项名称以便区分')
    return
  }
  items.value.forEach(item => { if (item.group_id === groupId) item.group_name = newName || undefined })
  const group = groups.value.find(group => group.groupId === groupId)
  if (group) group.groupName = newName
}
function handleRowCommand(command: string, row: DisplayRow) {
  if (!canEdit.value) return
  if (command === 'delete') { if (row.type === 'group-header') void requestDeleteGroup(row.groupId); else if (row.type === 'item') removeItem(row.item); return }
  if (command === 'ungroup') { cancelGroup(row.groupId); return }
  if (row.type === 'item' && command === 'move') { openMoveDialog([row.item]); return }
  if (row.type === 'item' && command === 'insert') { addItem(row.item.group_id || undefined, row.item.group_name || undefined, row.item); return }
  const rows = fullRows.value
  const peers = rows.filter(current => row.type === 'group-header' ? current.type === 'group-header' : current.type === 'item' && current.groupId === row.groupId)
  const peerIndex = peers.findIndex(current => current.key === row.key)
  const target = peers[peerIndex + (command === 'up' ? -1 : 1)]
  if (!target) return
  const block = row.type === 'group-header' ? getQuoteGroupBlock(rows, rows.indexOf(target)) : [target]
  const successor = command === 'up' ? target.key : rows[rows.indexOf(block[block.length - 1]!) + 1]?.key || (row.groupId ? rows.find(current => current.type === 'group-total' && current.groupId === row.groupId)?.key : null) || null
  applyDisplayRows(reorderQuoteDisplayRows(rows, row.key, successor))
}
function calcArea(item: OrderItemResponse) { return calcQuoteLineArea(item) }
function calcItemSubtotal(item: OrderItemResponse) { return calcQuoteLineSubtotal(item) }
function syncAreaQuantity(item: OrderItemResponse) { syncQuoteLineAreaQuantity(item) }
function pricingModeLabel(mode: OrderPricingMode) { return ({ quantity: '按数量', dimensions: '按尺寸计算面积', area: '直接填写面积' })[mode] }
async function changePricingMode(item: OrderItemResponse, mode: OrderPricingMode) {
  const current = getOrderPricingMode(item)
  if (!canEdit.value || mode === current) return
  const memory = pricingMemory.get(item) || {}
  const next = withOrderPricingMode(item, mode, memory[mode])
  try {
    await ElMessageBox.confirm(`计价方式：${pricingModeLabel(current)} → ${pricingModeLabel(mode)}；数量：${item.quantity}${item.unit || ''} → ${next.quantity}${next.unit || ''}；小计：¥${calcQuoteLineSubtotal(item).toFixed(2)} → ¥${calcQuoteLineSubtotal(next).toFixed(2)}。请核对数量、尺寸与单价。`, '切换计价方式', { confirmButtonText: '确认切换', cancelButtonText: '取消' })
    memory[current] = { quantity: item.quantity, unit: item.unit || '' }
    pricingMemory.set(item, memory)
    Object.assign(item, next)
  } catch { /* Cancellation keeps the current mode and values. */ }
}

const defaultUnits = ['㎡', 'm', '个', '套', '块', '件', '批', '次', '组', '台']
const recentUnits = ref<string[]>([])
const allUnits = computed(() => [...recentUnits.value.map(value => ({ value })), ...defaultUnits.map(value => ({ value }))])
function queryUnits(query: string, callback: (result: Array<{ value: string; disabled?: boolean }>) => void, current?: string) {
  const filtered = query && query !== current ? allUnits.value.filter(unit => unit.value.toLowerCase().includes(query.toLowerCase())) : allUnits.value
  callback([{ value: '选择', disabled: true }, ...filtered])
}
function addRecentUnit(unit: string) {
  if (!unit || defaultUnits.includes(unit)) return
  recentUnits.value = [unit, ...recentUnits.value.filter(value => value !== unit)].slice(0, 3)
}

function isExistingCustomer(value: string) {
  return customerOptions.value.some(customer => customer.id === value) || value === order.value?.customer_id
}
async function includeLinkedCustomer(customerId?: string | null) {
  if (!customerId || customerOptions.value.some(customer => customer.id === customerId)) return
  try {
    const customer = await getCustomer(customerId)
    if (!customerOptions.value.some(option => option.id === customer.id)) {
      customerOptions.value = [customer, ...customerOptions.value]
    }
  } catch {
    // Keep the original linked ID recognizable even if its option cannot be loaded.
  }
}
async function loadCustomers() {
  customerOptions.value = (await getCustomers({ page_size: 100 })).items
  await includeLinkedCustomer(order.value?.customer_id)
}
async function loadCustomerContacts(customerId: string) {
  if (!customerId || !isExistingCustomer(customerId)) { contactOptions.value = []; return }
  try { contactOptions.value = (await getCustomer(customerId)).contacts || [] } catch { contactOptions.value = [] }
}
function handleContactChange(name: string) {
  const contact = contactOptions.value.find(option => option.name === name)
  if (contact?.phone) form.contact_phone = contact.phone
}
function onCustomerVisible(visible: boolean) { if (visible) void loadCustomers() }
function onCustomerBlur() {
  if (form.customer_id) return
  const typed = customerSelectRef.value?.$el?.querySelector('input')?.value?.trim()
  if (typed) form.customer_id = typed
}
watch(() => form.customer_id, value => { if (value) void loadCustomerContacts(String(value)) })

function openProductPicker(item: OrderItemResponse) {
  if (!canEdit.value) return
  if (!form.customer_id) { ElMessage.warning('请先选择客户'); return }
  pendingPickerItem.value = item
  productPickerVisible.value = true
}
function clearProduct(item: OrderItemResponse) {
  item.product_id = undefined
  item.material_id = undefined
  item.process_id = undefined
  item.material_process = ''
}
function onProductPicked(product: ProductResponse) {
  if (!pendingPickerItem.value) return
  const item = pendingPickerItem.value
  const mode = getOrderPricingMode(item)
  const previousUnit = item.unit
  Object.assign(item, applyProductMaterialProcess(item, product))
  item.material_process = formatProductMaterialProcess(product)
  if (mode !== 'quantity') item.unit = '㎡'
  else if (item.unit === '㎡') item.unit = previousUnit
  if (product.pricing_method === 'area' && mode === 'quantity') void changePricingMode(item, 'dimensions')
  pendingPickerItem.value = null
}
function onProductUpdated(product: ProductResponse) {
  if (!pendingPickerItem.value || pendingPickerItem.value.product_id !== product.id) return
  Object.assign(pendingPickerItem.value, applyProductMaterialProcess(pendingPickerItem.value, product))
  if (getOrderPricingMode(pendingPickerItem.value) !== 'quantity') pendingPickerItem.value.unit = '㎡'
}

function buildHeaderPayload() {
  const header = {
    discount_amount: form.discount_amount,
    tax_rate: form.tax_rate,
    project_name: form.project_name.trim(),
    department: form.department.trim() || null,
    contact_person: form.contact_person.trim() || null,
    contact_phone: form.contact_phone.trim() || null,
    delivery_deadline: form.delivery_deadline || null,
    installation_address: form.installation_address.trim() || null,
    remark: form.remark.trim() || null,
  }
  return { ...header, ...(isExistingCustomer(form.customer_id) ? { customer_id: form.customer_id } : { customer_name: form.customer_id.trim() }) }
}

function buildPayload() {
  if (!order.value?.updated_at) throw new Error('订单版本信息缺失，请刷新页面后重试')
  const serializedItems = items.value.map((item, index) => serializeOrderItemDraft(item, index))
  return {
    reason: reason.value.trim(),
    expected_updated_at: order.value.updated_at,
    header: buildHeaderPayload(),
    items: serializedItems,
    groups: buildOrderGroupPayload(items.value, [], groups.value),
  }
}

async function handleSave(confirmNow = false) {
  if (saving.value || uploadingImages.value.size) return
  if (!canEdit.value) return
  if (fromContract.value && (!framework.value || framework.value.id !== route.query.framework ||
    framework.value.customer !== form.customer_id || !auth.canAll(['contract:read','contract:update']))) {
    ElMessage.warning('请从有效的框架合同重新进入'); return
  }
  if (!form.customer_id.trim()) { ElMessage.warning('请先选择或填写客户'); return }
  if (!form.project_name.trim()) { ElMessage.warning('请填写项目名称'); return }
  const unnamed = items.value.find(item => !item.item_name.trim())
  if (unnamed) { collapsedGroupIds.value.delete(unnamed.group_id || ''); ElMessage.warning('请填写所有明细的项目内容，已展开未填写的分项'); return }
  const invalidArea = items.value.findIndex(item => item.use_area && calcQuoteLineArea(item) <= 0)
  if (invalidArea >= 0) { const item = items.value[invalidArea]!; collapsedGroupIds.value.delete(item.group_id || ''); expandedRowKeys.value = [rowKeyFor(item)]; ElMessage.warning(`第 ${invalidArea + 1} 条明细按尺寸计价，请填写有效的宽、高和件数`); return }
  if (isCreate.value) {
    if (!items.value.length || !form.order_date) { ElMessage.warning('请填写下单日期并添加明细'); return }
    saving.value = true
    try {
      const result = await createOrder({request_id: creationRequestId, capture_id: typeof route.query.capture_id === 'string' ? route.query.capture_id : undefined, order_date: form.order_date, header: buildHeaderPayload(),
        items: items.value.map((item, index) => serializeOrderItemDraft(item, index)), groups: buildOrderGroupPayload(items.value, [], groups.value)})
      captureCleanSnapshot()
      if (fromContract.value && framework.value) {
        try {
          await linkOrdersToContract(framework.value.id, [result.id])
        } catch {
          ElMessage.warning('订单已保存，合同关联未确认。请核对合同项目，无需重复建单')
          await router.replace('/orders/'+result.id)
          return
        }
      }
      if (confirmNow && auth.can('order:change_status')) {
        try {
          await changeOrderStatus(result.id, { to_status: 'confirmed' })
          ElMessage.success('订单已保存并确认')
        } catch {
          ElMessage.warning('订单已保存，请在详情核对确认状态，无需重新建单')
        }
      } else ElMessage.success('订单已保存为待确认，确认后即可安排执行')
      await router.replace(`/orders/${result.id}`)
    } catch (error: unknown) { ElMessage.error(error instanceof Error ? error.message : '保存失败，请重试') }
    finally { saving.value = false }
    return
  }
  if (!reason.value.trim()) { ElMessage.warning('请填写订单变更原因'); return }
  const diff = buildOrderBatchItemDiff(originalItems.value, items.value)
  const groupPayload = buildOrderGroupPayload(items.value, [], groups.value)
  const hasGroupChange = JSON.stringify(groupPayload) !== JSON.stringify(buildOrderGroupPayload(originalItems.value, [], originalGroups.value))
  if (!diff.added.length && !diff.updated.length && !diff.deleted.length && !hasGroupChange && !hasHeaderChanges()) {
    ElMessage.info('没有检测到需要保存的修改')
    return
  }
  saving.value = true
  try {
    const payload = buildPayload()
    const impact = await previewOrderEdit(orderId.value, payload)
    preview.value = impact
    if (!impact.can_apply) {
      ElMessage.warning(impact.lock_reasons.map(item => item.message).join('；') || '当前订单不可修改')
      return
    }
    pendingPayload.value = payload
    if (impact.requires_confirmation) {
      highRiskAcknowledged.value = false
      impactDialogVisible.value = true
      return
    }
    await applyOrderEdit(impact, payload)
  } catch (error: unknown) {
    ElMessage.error(error instanceof Error ? error.message : '订单保存失败，请刷新后重试')
  } finally {
    saving.value = false
  }
}

function hasHeaderChanges() {
  if (!order.value) return false
  const header = buildHeaderPayload()
  return Object.entries(header).some(([field, value]) => {
    if (field === 'customer_id') return value !== (order.value?.customer_id || null)
    if (field === 'customer_name') return value !== (order.value?.customer_name || null)
    if (field === 'delivery_deadline') return value !== (order.value?.delivery_deadline ? order.value.delivery_deadline.slice(0, 10) : null)
    return value !== ((order.value as Record<string, unknown>)[field] || null)
  })
}

async function applyOrderEdit(impact: OrderEditImpactResponse, payload: ReturnType<typeof buildPayload>) {
  const result = await saveOrderEdit(orderId.value, {
    ...payload,
    preview_id: impact.preview_id,
    plan_hash: impact.plan_hash,
    preview_expires_at: impact.preview_expires_at,
    confirm_high_risk: highRiskAcknowledged.value,
  })
  order.value = result
  items.value = (result.items || []).map(item => migrateLegacyQuoteDimensions({ ...item }))
  originalItems.value = items.value.map(item => ({ ...item }))
  rebuildGroups(result)
  captureCleanSnapshot()
  impactDialogVisible.value = false
  preview.value = null
  pendingPayload.value = null
  highRiskAcknowledged.value = false
  await fetchItemEditability()
  if (impact.auto_recycle || result.change_batch?.auto_recycled) {
    ElMessage.success('订单有效明细已全部删除，订单已移入回收站')
    await router.push('/orders/recycle')
    return
  }
  if (impact.bank_receipt_impacts?.some(row => row.action === 'review')) {
    ElMessage.warning('订单已保存，收款待财务核对')
  } else {
    ElMessage.success(result.change_batch?.status === 'PENDING_ADJUSTMENT' ? '订单已保存，部分关联事实已进入待复核' : '订单保存成功')
  }
}

async function confirmImpactAndApply() {
  if (!preview.value || !pendingPayload.value) { ElMessage.warning('预检信息已失效，请重新保存'); return }
  saving.value = true
  try { await applyOrderEdit(preview.value, pendingPayload.value) } catch (error: unknown) { ElMessage.error(error instanceof Error ? error.message : '订单保存失败，请刷新后重试') } finally { saving.value = false }
}
function cancelImpactConfirmation() {
  impactDialogVisible.value = false
  preview.value = null
  pendingPayload.value = null
  highRiskAcknowledged.value = false
}

async function handleImageUpload(option: { file: File }, item: OrderItemResponse) {
  const key = rowKeyFor(item)
  if (saving.value || uploadingImages.value.has(key)) return
  uploadingImages.value.add(key)
  try {
    // 样图由附件接口授权登记，实际关联随明细的 image_url 一并保存。
    const result = await uploadAttachment('order_item', item.id || newRequestId(), option.file, 'image')
    item.image_url = `/uploads/${result.file_path}`
    ElMessage.success('样图已上传，保存订单后生效')
  } catch { ElMessage.error('样图上传失败，请重试') }
  finally { uploadingImages.value.delete(key) }
}


async function downloadTemplate() {
  const response = await apiClient.get('/orders/import-template', { responseType: 'blob' })
  const url = URL.createObjectURL(response.data)
  const link = document.createElement('a'); link.href = url; link.download = '订单明细模板.xlsx'; link.click(); URL.revokeObjectURL(url)
}
async function importItems(option: { file: File }) {
  try {
    const result = await previewOrderImport(option.file)
    const groupByName = new Map(groups.value.filter(group => group.groupName).map(group => [group.groupName!, group.groupId]))
    const imported = result.items.map(raw => {
      let groupId = raw.group_name ? groupByName.get(raw.group_name) : undefined
      if (raw.group_name && !groupId) { groupId = newRequestId(); groupByName.set(raw.group_name, groupId); groups.value.push({ groupId, groupName: raw.group_name }) }
      return { ...newItem(), ...raw, id: '', group_id: groupId } as OrderItemResponse
    })
    items.value = [...items.value.filter(item => item.id || item.item_name.trim() || item.material_process || item.unit_price || item.other_fee), ...imported]
    reindexItems()
    ElMessage.success(`已载入 ${imported.length} 条明细，保存订单后生效`)
  } catch (error: unknown) { ElMessage.error(error instanceof Error ? error.message : '导入失败') }
}

async function fetchItemEditability() { try { itemEditability.value = await getOrderItemEditability(orderId.value) } catch { itemEditability.value = null } }
function rebuildGroups(data: OrderDetailResponse) {
  groupColors.reset()
  const definitions = [...(data.groups || [])].sort((a, b) => a.sort_order - b.sort_order).map(group => ({ groupId: group.group_id, groupName: group.group_name || '' }))
  items.value = normalizeOrderItemGroups(items.value, definitions)
  groups.value = buildOrderItemSections(items.value, definitions).filter(section => section.groupId).map(section => ({ groupId: section.groupId, groupName: definitions.find(group => group.groupId === section.groupId)?.groupName ?? section.groupName }))
  originalGroups.value = groups.value.map(group => ({ ...group }))
  originalItems.value = items.value.map(item => ({ ...item }))
  expandedRowKeys.value = []
  selectedItems.value = []
  tableRef.value?.clearSelection()
}
async function fetchOrder() {
  loading.value = true
  try {
    const data = await getOrder(orderId.value)
    if (!data) throw new Error('订单不存在')
    order.value = data
    await includeLinkedCustomer(data.customer_id)
    Object.assign(form, {
      discount_amount: data.discount_amount || 0,
      tax_rate: data.tax_rate || 0,
      customer_id: data.customer_id || data.customer_name || '',
      project_name: data.project_name || '',
      department: data.department || '',
      contact_person: data.contact_person || '',
      contact_phone: data.contact_phone || '',
      delivery_deadline: data.delivery_deadline ? data.delivery_deadline.slice(0, 10) : '',
      installation_address: data.installation_address || '',
      remark: data.remark || '',
    })
    items.value = (data.items?.length ? data.items : [newItem()]).map(item => migrateLegacyQuoteDimensions({ ...item }))
    originalItems.value = items.value.map(item => ({ ...item }))
    rebuildGroups(data)
    await fetchItemEditability()
    captureCleanSnapshot()
  } finally { loading.value = false }
}

function goBack() { router.push(isCreate.value ? '/orders' : `/orders/${orderId.value}`) }

function statusLabel(status: string) {
  const labels: Record<string, string> = { pending_confirm: '待确认', confirmed: '已确认', designing: '设计中', in_production: '生产中', in_installation: '安装中', completed: '已完成', cancelled: '已取消' }
  return labels[status] || status
}
function statusColor(status: string) {
  const colors: Record<string, 'primary' | 'success' | 'warning' | 'info' | 'danger'> = { pending_confirm: 'warning', confirmed: 'info', completed: 'success', cancelled: 'danger' }
  return colors[status] || 'info'
}
function mutationDecisionLabel(decision: string) {
  const labels: Record<string, string> = { DIRECT_APPLY: '本次变更可直接应用', CONFIRM_AND_REFRESH: '确认后刷新可安全更新的关联项', APPROVAL_AND_ADJUSTMENT: '确认后修改，并保留事实生成差异/待调整项', BLOCK: '本次变更被阻断' }
  return labels[decision] || decision
}
function mutationOperationLabel(operation: string) { return operation === 'add' ? '新增' : operation === 'update' ? '修改' : '作废' }
function displayValue(value: unknown) { return value === null || value === undefined || value === '' ? '-' : String(value) }
function amountFromDiff(value: Record<string, unknown> | null | undefined) { return value?.subtotal_amount == null ? '-' : `¥${Number(value.subtotal_amount).toFixed(2)}` }
function relationTypeLabel(type: string) { return ({ document: '订单级', item: '明细级', snapshot: '快照', source: '来源引用' } as Record<string, string>)[type] || type }
function relationStatusLabel(status?: string | null) { return ({ draft: '草稿', pending: '待处理', confirmed: '已确认', accepted: '已验收', completed: '已完成', settled: '已结算', active: '有效', cancelled: '已取消', in_progress: '进行中', rejected: '已驳回', approved: '已审批' } as Record<string, string>)[status || ''] || status || '-' }
function relationActionLabel(action: string) { return ({ remove_task_link: '移除当前任务关联', refresh_plan: '自动刷新执行计划', refresh_draft: '自动刷新草稿快照', refresh_plan_or_review: '刷新计划或标记复核', preserve_fact_and_reconcile: '保留事实并重新核对', preserve_fact_and_adjust: '保留事实并生成差异调整', preserve_fact_and_review: '保留事实并待复核', review_required: '必须人工复核' } as Record<string, string>)[action] || action }
function riskLabel(risk: string) { return risk === 'high' ? '高' : risk === 'medium' ? '中' : '低' }
function riskTagType(risk: string) { return (risk === 'high' ? 'danger' : risk === 'medium' ? 'warning' : 'success') as 'success' | 'warning' | 'danger' }

function toChineseAmount(value: number): string {
  const digits = ['零', '壹', '贰', '叁', '肆', '伍', '陆', '柒', '捌', '玖']
  const units = ['', '拾', '佰', '仟']
  const bigUnits = ['', '万', '亿']
  if (value === 0) return '零元整'
  const negative = value < 0
  value = Math.abs(value)
  const integer = Math.floor(value)
  const cents = Math.round((value - integer) * 100)
  const jiao = Math.floor(cents / 10)
  const fen = cents % 10
  let result = ''
  if (integer > 0) {
    const text = String(integer)
    let zero = false
    for (let index = 0; index < text.length; index++) {
      const digit = Number(text[index])
      const position = text.length - 1 - index
      const unitIndex = position % 4
      const bigIndex = Math.floor(position / 4)
      if (digit === 0) {
        zero = true
        if (unitIndex === 0 && bigUnits[bigIndex]) { result += bigUnits[bigIndex]; zero = false }
      } else {
        if (zero) { result += '零'; zero = false }
        result += digits[digit] + units[unitIndex]
        if (unitIndex === 0 && bigUnits[bigIndex]) result += bigUnits[bigIndex]
      }
    }
    result += '元'
  }
  if (!jiao && !fen) result += '整'
  else { if (jiao) result += digits[jiao] + '角'; else if (integer) result += '零'; if (fen) result += digits[fen] + '分' }
  return (negative ? '负' : '') + result
}

onMounted(async () => {
  const stored = localStorage.getItem('quoteEditor_recentUnits')
  if (stored) { try { recentUnits.value = JSON.parse(stored) } catch { recentUnits.value = [] } }
  await loadCustomers()
  if (isCreate.value) {
    items.value = [newItem()]
    if (typeof route.query.framework === 'string' && auth.canAll(['contract:read','contract:update'])) {
      const contract = await getContract(route.query.framework)
      if (contract.contract_type !== '框架合同' || !contract.customer_id) {
        ElMessage.warning('框架合同或客户无效'); return
      }
      await includeLinkedCustomer(contract.customer_id)
      if (!isExistingCustomer(contract.customer_id)) {
        ElMessage.warning('合同客户无法加载，请检查客户权限'); return
      }
      framework.value = {id:contract.id, customer:contract.customer_id, number:contract.contract_no}
      form.customer_id = contract.customer_id
    } else if (typeof route.query.capture_id === 'string') {
      const capture = await get<{ document_name?: string; session_code: string }>(`/cdr/captures/${route.query.capture_id}`)
      form.project_name = capture.document_name || '图稿订单'
      items.value[0]!.item_name = capture.document_name || '图稿明细（待完善）'
      form.remark = `来源：图稿采集 ${capture.session_code}，请核对规格、材质和价格`
    }
    captureCleanSnapshot()
  }
  else await fetchOrder()
})
</script>

<style scoped>
.page { padding: 0; }
.page-title-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
.title-actions { display: flex; gap: 8px; margin-top: 16px; }
.title-meta { display: flex; align-items: center; gap: 12px; color: var(--ad-text-secondary); font-size: 13px; }
.section-card { background: var(--ad-card); border: 1px solid var(--ad-border); color: var(--ad-text); }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.toolbar, .row-actions, .group-header-content, .dimension-cell, .area-cell, .image-cell { display: flex; align-items: center; gap: 6px; }
.dimension-cell :deep(.el-input-number) { width: 92px; }
.group-header-content .group-header-drag { flex: 0 0 auto; font-weight: 600; cursor: grab; user-select: none; }
.group-header-content :deep(.el-input) { flex: 1; }
.summary-card { margin-top: 16px; }
.summary-item { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.summary-item.total { border-top: 1px solid var(--ad-border); padding-top: 10px; margin-top: 10px; font-size: 18px; color: var(--el-color-danger); }
.amount-words { text-align: right; color: var(--ad-text-secondary); font-size: 13px; margin-top: 4px; }
.impact-section-title { font-weight: 600; color: var(--ad-text); margin: 12px 0 8px; }
.amount-up { color: var(--el-color-success); }
.amount-down { color: var(--el-color-danger); }
.row-drag-handle { cursor: grab; color: var(--ad-text-secondary); display: inline-flex; user-select: none; }
.row-drag-handle:hover, .group-header-drag:hover { color: var(--ad-primary, var(--el-color-primary)); }
.item-image { width: 32px; height: 32px; border-radius: 4px; cursor: pointer; }
.muted { color: var(--ad-text-secondary); }
:deep(.quote-group-row td) { background: rgba(var(--ad-g), 0.07) !important; }
:deep(.quote-group-row td:first-child) { box-shadow: inset 3px 0 0 rgba(var(--ad-g), 0.65); }
:deep(.group-card-gap td) { border-top: 8px solid var(--ad-card) !important; }
:deep(.group-header-row td:not(:first-child)) { box-shadow: inset 0 2px 0 rgba(var(--ad-g), 0.65); }
:deep(.group-header-row td:first-child) { box-shadow: inset 3px 0 0 rgba(var(--ad-g), 0.65), inset 0 2px 0 rgba(var(--ad-g), 0.65); }
:deep(.el-table .el-input-number) { width: 100%; }
:deep(.ad-drag-ghost) { opacity: 0.4; }
:deep(.el-table.el-table--scrollable-x .el-scrollbar__view) { padding-bottom: 12px; }
:deep(.el-table.el-table--scrollable-x .el-table__body-wrapper) { margin-bottom: 8px; }
.detail-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.toolbar { flex-wrap: wrap; }
.card-header { gap: 12px; flex-wrap: wrap; }
.group-header-content { flex-wrap: wrap; }
.group-header-content :deep(.el-input) { max-width: 300px; min-width: 120px; }
.group-summary { font-weight: 600; white-space: nowrap; }
.spec-button { height: auto; padding: 6px 0; white-space: normal; line-height: 1.5; text-align: left; }
.spec-button :deep(span) { display: block; }
.item-expanded { padding: 16px 24px; background: var(--ad-bg-secondary, var(--ad-card)); }
.item-settings { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 0 20px; }
.item-settings :deep(.el-form-item) { min-width: 0; }
.item-settings :deep(.el-input-number), .item-settings :deep(.el-select) { width: 100%; }
.dimension-cell { width: 100%; }
.dimension-cell :deep(.el-input-number) { flex: 1; min-width: 0; }
.dimension-cell :deep(.el-select) { width: 64px; flex: 0 0 64px; }
.item-remark { grid-column: 1 / -1; }
.calculation-note { color: var(--ad-text); margin-bottom: 6px; overflow-wrap: anywhere; }
:deep(.group-header-row .el-table__expand-icon), :deep(.group-header-row .el-checkbox) { visibility: hidden; pointer-events: none; }
@media (max-width: 760px) { .page-title-row { flex-wrap: wrap; } .title-actions { margin-top: 0; } .title-meta { flex-wrap: wrap; } .item-expanded { padding: 12px; } .summary-card :deep(.el-col) { flex: 0 0 100%; max-width: 100%; } }
</style>
