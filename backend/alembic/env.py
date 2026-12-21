from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context
from app.core.config import settings
from app.models.base import Base

# Import all models so Base.metadata knows about them
from app.models.user import User, Role, Permission
from app.models.user_preferences import UserPreference
from app.models.system_branding import SystemBranding
from app.models.customer import Customer, CustomerContact
from app.models.product import ProductCategory, Product, Material, Process, PriceRule, MaterialPriceVersion
from app.models.cdr_quote import (
    PriceRuleSet, CdrPriceRule,
    CustomerPriceAgreement, QuoteVersion, QuoteLine, QuoteLineProcess,
    QuoteApproval, QuoteAuditLog, CdrDevice, CdrCaptureSession, DrawingSnapshot,
    QuoteGeometry,
)
from app.models.business_document import (
    BusinessDocument,
    BusinessDocumentItem,
    BusinessDocumentGroup,
    BusinessDocumentStatusLog,
    BusinessDocumentVersion,
)
from app.models.operation_log import OperationLog
from app.models.order_review import reviews
from app.models.task import DesignTask, ProductionTask, InstallationTask, Attachment
from app.models.task_order_item_link import TaskOrderItemLink
from app.models.task_item_status_log import TaskItemStatusLog
from app.models.payment import Payment, PaymentAllocation, CustomerStatement, Expense
from app.models.payable import PayablePayment
from app.models.company_account import CompanyAccount
from app.models.bank_ledger import BankLedgerEntry
from app.models.finance_category import FinanceCategory, FinanceCategoryAlias
from app.models.finance_reconciliation import (
    FinancePaymentDateReconciliation,
    FinanceCostOverlapReview,
)
from app.models.outsource import OutsourceVendor, OutsourceTask, OutsourcePayment
from app.models.inventory import InventoryItem, StockRecord
from app.models.project_cost import ProjectCost, ProjectCostItemLink
from app.models.chat import Conversation, ConversationMember, Message, MessageReadReceipt, UserPresence
from app.models.notification import Notification
from app.models.acceptance import AcceptanceForm, AcceptanceItem, AcceptanceAttachment
from app.models.contract import Contract, ContractDocument
from app.models.framework_contract import FrameworkContractProject, FrameworkContractProjectDocument
from app.models.vehicle import (
    Vehicle, VehicleDriver, VehicleUseRequest, VehicleDispatch, VehicleTripRecord,
    VehicleFuelRecord, VehicleMaintenanceRecord, VehicleCertificate, VehicleIncident,
    VehicleCostAllocation, VehicleAgentDraft,
)
from app.models.aerial import (
    AerialVehicle, AerialPersonnel, AerialDailyLedger, AerialLedgerParticipant, AerialPersonnelExpense,  # noqa: F401
    AerialPersonnelWage, AerialVehicleCost, AerialSafetyCheck,
    AerialLedgerAttachment, AerialAgentDraft, AerialLedgerSettlement, AerialReceiptMatch,  # noqa: F401
    AerialReceiptRefund,  # noqa: F401
)
# These modules were previously imported after run_migrations_online(), which
# left their tables out of Base.metadata during alembic check/upgrade.
from app.models.ai_task_route import AITaskRoute
from app.models.ai_request import AIRequest
from app.models.ai_usage_daily import AIUsageDaily
from app.models.ai_health_check import AIHealthCheck
from app.models.ai_prompt_template import AIPromptTemplate
from app.models.ai_prompt_version import AIPromptVersion
from app.models.ai_prompt_execution_log import AIPromptExecutionLog
from app.models.ai_model import AIModel
from app.models.ai_provider import AIProvider
from app.models.attendance import AttendanceRule, AttendanceRecord, AttendanceBusinessSource  # noqa: F401
from app.models.department import Department
from app.models.employee import Employee
from app.models.order_task_assignee import OrderTaskAssignee
from app.models.employment_history import EmploymentHistory
from app.models.leave import LeaveRequest
from app.models.salary import SalaryRecord
from app.models.salary_accounting import (
    SalaryCostAllocation,  # noqa: F401
    SalaryCostAllocationBatch,  # noqa: F401
    SalaryPaymentClaim,  # noqa: F401
)
from app.models.salary_grid import (
    SalaryItem,
    SalaryItemTemplate,
    SalaryGridValue,
    SalaryParam,
    SalaryParamValue,
)
from app.models.salary_rule import SalaryRule
from app.models.salary_operation_rule import SalaryOperationRule  # noqa: F401
from app.ai_assistant.models import AiChatSession, AiChatMessage, AiToolCallLog, AiPendingAction, AiOperationAuditLog

config = context.config
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL_SYNC)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_object(object_, name, type_, reflected, compare_to):
    """Keep legacy production objects while allowing additive migrations.

    The current database predates the unified model metadata and contains
    retired columns, indexes, and constraints. Autogenerate must not propose
    destructive drops for those objects, nor rewrite existing column
    nullability/defaults/comments merely because the legacy schema differs.
    New tables, columns, indexes, and constraints are still compared and can
    be introduced through an explicit reviewed migration.
    """
    if reflected and compare_to is None:
        return False
    if type_ == "column" and not reflected and compare_to is not None:
        return False
    return True


def run_migrations_offline():
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        include_object=include_object,
        compare_server_default=False,
        compare_comments=False,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            compare_server_default=False,
            compare_comments=False,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
