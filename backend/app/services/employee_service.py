import logging
from datetime import datetime, date
from uuid import UUID
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.employee_repo import EmployeeRepository
from app.services.number_generator import generate_employee_no
from app.services.user_service import UserService
from app.models.employee import Employee
from app.models.user import User
from app.services.attendance_summary_service import business_today
from app.services.vehicle_people import close_assignments

logger = logging.getLogger(__name__)

def _convert_license_expire_date(data: dict) -> dict:
    """license_expire_date: 空串/None -> None，ISO 字符串 -> datetime（列是 DateTime）。"""
    if "license_expire_date" in data:
        raw = data.get("license_expire_date")
        data["license_expire_date"] = datetime.fromisoformat(raw) if raw else None
    return data

class EmployeeService:
    def __init__(self, db: AsyncSession): self.db = db; self.repo = EmployeeRepository(db)
    async def list_employees(self, page=1, page_size=20, keyword=None, dept=None, status=None):
        skip = (page-1)*page_size
        emps, total = await self.repo.list(skip, page_size, keyword, dept, status)
        return [self._d(e) for e in emps], total
    async def get_employee(self, eid): e = await self.repo.get_by_id(eid); return self._d(e) if e else None
    async def create_employee(self, data):
        data = dict(data)
        raw_user_id = data.pop("user_id", None)
        if raw_user_id not in (None, ""):
            raise ValueError("员工账号由员工档案自动生成，不能手工指定")
        await self._validate_department(data)
        role_ids = data.pop("role_ids", [])
        initial_password = data.pop("initial_password", None)
        if not data.get("employee_no"):
            data["employee_no"] = await generate_employee_no(self.db)
        data["employee_no"] = str(data["employee_no"]).strip()
        if not data["employee_no"]:
            raise ValueError("工号不能为空")
        if await self.repo.get_by_employee_no(data["employee_no"]):
            raise ValueError("工号已存在，请重新输入")

        employee_status_active = (
            data.get("employment_status", "active") == "active"
            and data.get("is_active", True) is True
        )
        account = await UserService(self.db).provision_employee_user(
            employee_no=data["employee_no"],
            real_name=data["name"],
            phone=data.get("phone"),
            role_ids=role_ids,
            initial_password=initial_password,
            is_active=employee_status_active,
            id_card=data.get("id_card"),
        )
        binding_user = account["user"]
        data["user_id"] = binding_user.id
        _convert_license_expire_date(data)
        employee = await self.repo.create(data)
        # Make the just-created relationship available to the response even
        # before SQLAlchemy performs a refresh/commit.
        employee.user = binding_user
        await self._record_history(employee, "hire", employee.hire_date or business_today())
        result = self._d(employee)
        result.update({
            "user_username": binding_user.username,
            "user_real_name": binding_user.real_name,
            "user_is_active": binding_user.is_active,
            "initial_password": account["initial_password"],
        })
        return result
    async def update_employee(self, eid, data):
        e = await self.repo.get_by_id(eid)
        if not e: raise ValueError("员工不存在")
        data = dict(data)
        if "user_id" in data:
            raise ValueError("请在“登录账号”绑定操作中修改账号关系")
        previous = (e.department, e.position, e.employment_status)
        await self._validate_department(data, e.department)
        was_active = e.employment_status == "active" and e.is_active is True
        _convert_license_expire_date(data)
        employee = await self.repo.update(e, data)
        is_active = employee.employment_status == "active" and employee.is_active is True
        if not is_active or employee.resignation_date:
            await close_assignments(self.db, employee.id, employee.resignation_date or business_today())
        if was_active and not is_active:
            await self._disable_linked_user(employee)
        if previous[2] != employee.employment_status and employee.employment_status == "resigned":
            await self._record_history(employee, "resignation", employee.resignation_date or business_today(), previous)
        elif previous[:2] != (employee.department, employee.position):
            await self._record_history(employee, "transfer", business_today(), previous)
        return self._d(employee)

    async def _validate_department(self, data, original=None):
        code = data.get("department")
        if code and code != original:
            from app.models.department import Department
            active = await self.db.scalar(select(Department.id).where(Department.code == code,
                Department.is_active.is_(True), Department.deleted_at.is_(None)))
            if active is None:
                raise ValueError("请选择启用的部门")

    async def _record_history(self, employee, kind, when, previous=None):
        from app.models.employment_history import EmploymentHistory
        previous = previous or (None, None, None)
        self.db.add(EmploymentHistory(employee_id=employee.id, change_type=kind, change_date=when,
            previous_department=previous[0], previous_position=previous[1], new_department=employee.department,
            new_position=employee.position, is_automatic=True, reason="员工档案变动自动记录"))
        await self.db.flush()

    async def handover(self, eid, include_salary=False):
        from app.models.business_document import BusinessDocument
        from app.models.task import DesignTask, ProductionTask, InstallationTask
        from app.models.order_task_assignee import OrderTaskAssignee
        from app.models.salary import SalaryRecord
        from app.services.salary_service import SalaryRecordService
        from sqlalchemy import or_
        employee = await self.repo.get_by_id(eid)
        if employee is None:
            raise ValueError("员工不存在")
        tasks = []
        assigned_docs = select(OrderTaskAssignee.document_id).where(OrderTaskAssignee.employee_id == eid)
        for model, no, label, path in [(DesignTask, "design_no", "设计", "design-tasks"),
                (ProductionTask, "production_no", "制作", "production-tasks"),
                (InstallationTask, "installation_no", "安装", "installation-tasks")]:
            conditions = [model.document_id.in_(assigned_docs)]
            if employee.user_id:
                conditions.append(model.assigned_to == employee.user_id)
            project_name = func.coalesce(BusinessDocument.project_name, model.project_name)
            rows = (await self.db.execute(
                select(model, project_name)
                .outerjoin(BusinessDocument, (BusinessDocument.id == model.document_id) & (BusinessDocument.doc_type == "order"))
                .where(or_(*conditions), model.scope_status == "active",
                       model.status.notin_(["completed", "confirmed", "cancelled", "rolled_back"]))
            )).unique().all()
            tasks.extend(dict(id=str(t.id), task_no=getattr(t, no), task_type=label, project_name=name,
                url=f"/{path}/{t.id}") for t, name in rows)
        unpaid = []
        if include_salary:
            for record in (await self.db.execute(select(SalaryRecord).where(SalaryRecord.employee_id == eid))).scalars().all():
                _, _, remaining, _ = await SalaryRecordService(self.db)._payment_summary(record)
                if remaining > 0:
                    unpaid.append(dict(month=record.month, remaining_amount=remaining))
        return dict(tasks=tasks, unpaid_salaries=unpaid)

    @staticmethod
    def _coerce_user_id(raw_user_id) -> UUID:
        if isinstance(raw_user_id, UUID):
            return raw_user_id
        try:
            return UUID(str(raw_user_id))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("登录账号编号格式不正确，请重新选择") from exc

    async def _load_bindable_user(self, user_id: UUID):
        result = await self.db.execute(
            select(User).where(
                User.id == user_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
        user = result.scalar_one_or_none()
        if user is None:
            raise ValueError("登录账号不存在或已停用，请重新选择")
        return user

    async def _ensure_user_not_bound(self, user_id: UUID, employee_id: UUID | None = None):
        conditions = [
            Employee.user_id == user_id,
            Employee.deleted_at.is_(None),
        ]
        if employee_id is not None:
            conditions.append(Employee.id != employee_id)
        result = await self.db.execute(select(Employee).where(*conditions))
        employee = result.scalar_one_or_none()
        if employee is not None:
            raise ValueError(
                f"该登录账号已绑定员工“{employee.employee_no} {employee.name}”，请先解除原绑定"
            )

    async def list_account_options(self, employee_id: UUID | None = None):
        conditions = [
            Employee.user_id == User.id,
            Employee.deleted_at.is_(None),
        ]
        if employee_id is not None:
            conditions.append(Employee.id != employee_id)
        bound_to_other = exists(select(Employee.id).where(*conditions))
        result = await self.db.execute(
            select(User)
            .where(
                User.is_active.is_(True),
                User.deleted_at.is_(None),
                ~bound_to_other,
            )
            .order_by(User.real_name.asc().nullslast(), User.username.asc())
        )
        return [
            {
                "id": str(user.id),
                "username": user.username,
                "real_name": user.real_name,
            }
            for user in result.scalars().all()
        ]

    async def bind_user(self, employee_id: UUID, raw_user_id):
        employee = await self.repo.get_by_id(employee_id)
        if not employee:
            raise ValueError("员工不存在")

        if raw_user_id in (None, ""):
            employee.user_id = None
            await self.db.flush()
            return self._d(employee)

        if employee.employment_status != "active" or employee.is_active is not True:
            raise ValueError("只有在职且启用的员工档案可以绑定登录账号")
        user_id = self._coerce_user_id(raw_user_id)
        user = await self._load_bindable_user(user_id)
        await self._ensure_user_not_bound(user_id, employee_id)
        employee.user_id = user_id
        await self.db.flush()
        result = self._d(employee)
        result.update({"user_username": user.username, "user_real_name": user.real_name})
        return result
    async def delete_employee(self, eid):
        e = await self.repo.get_by_id(eid)
        if not e: return False
        await self.repo.soft_delete(e)
        await close_assignments(self.db, e.id, business_today())
        await self._disable_linked_user(e)
        return True

    async def _disable_linked_user(self, employee) -> None:
        linked_user = getattr(employee, "user", None)
        if linked_user is None and getattr(employee, "user_id", None):
            result = await self.db.execute(
                select(User).where(User.id == employee.user_id, User.deleted_at.is_(None))
            )
            linked_user = result.scalar_one_or_none()
        if linked_user is None:
            return
        if getattr(linked_user, "is_active", False):
            linked_user.is_active = False
            linked_user.token_version = (getattr(linked_user, "token_version", 1) or 1) + 1
            await self.db.flush()
    def _d(self, e):
        linked_user = getattr(e, "user", None)
        if not isinstance(linked_user, User):
            linked_user = None
        return {"id": str(e.id), "employee_no": e.employee_no, "name": e.name, "phone": e.phone,
            "gender": e.gender, "ethnicity": e.ethnicity,
            "birth_date": e.birth_date.isoformat() if e.birth_date else None,
            "department": e.department, "position": e.position,
            "employment_type": e.employment_type, "employment_status": e.employment_status,
            "hire_date": e.hire_date.isoformat() if e.hire_date else None,
            "resignation_date": e.resignation_date.isoformat() if e.resignation_date else None,
            "id_card": e.id_card, "education": e.education,
            "license_no": e.license_no, "license_type": e.license_type,
            "license_expire_date": e.license_expire_date.isoformat() if e.license_expire_date else None,
            "id_card_front_url": e.id_card_front_url, "id_card_back_url": e.id_card_back_url,
            "emergency_contact": e.emergency_contact, "emergency_phone": e.emergency_phone,
            "skills": e.skills if isinstance(e.skills, list) else [],
            "bank_name": e.bank_name, "bank_account": e.bank_account, "address": e.address,
            "user_id": str(e.user_id) if e.user_id else None,
            "user_username": linked_user.username if linked_user else None,
            "user_real_name": linked_user.real_name if linked_user else None,
            "user_is_active": linked_user.is_active if linked_user else None,
            "remark": e.remark, "is_active": e.is_active,
            "created_at": e.created_at.isoformat() if e.created_at else None}
