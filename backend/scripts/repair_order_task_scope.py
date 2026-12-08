#!/usr/bin/env python3
"""Safely backfill the documented legacy scope gap for one completed order.

Preview is read-only by default. Applying requires an explicit backup
reference, locks the order/task rows, verifies the recorded completion and
follow-up events, writes only missing item links, and reconciles order status
through the normal task-service stage predicates.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from uuid import UUID


PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
os.chdir(PROJECT_ROOT)

ORDER_NO = "O20260706-0005"
REPAIR_KEY = "order-task-scope:O20260706-0005:legacy-completion:v1"
TARGET_ITEM_NAME = "亚克力盒子"
FOLLOWUP_ITEM_NAME = "展板"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="写入修复；必须同时提供备份路径和 SHA-256。默认只读预览。",
    )
    parser.add_argument("--backup-reference", help="修复前数据库备份归档路径")
    parser.add_argument("--backup-sha256", help="修复前数据库备份归档的 SHA-256")
    parser.add_argument(
        "--operator-name",
        default="Codex 数据修复",
        help="写入操作审计的执行者名称",
    )
    parser.add_argument("--operator-id", help="可选的操作人 UUID")
    parser.add_argument(
        "--database-name",
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()
    if args.apply and (not args.backup_reference or not args.backup_sha256):
        parser.error("--apply 必须提供 --backup-reference 和 --backup-sha256")
    if args.apply and not re.fullmatch(r"[a-fA-F0-9]{64}", args.backup_sha256):
        parser.error("--backup-sha256 必须是 64 位十六进制 SHA-256")
    if not args.apply and (args.backup_reference or args.backup_sha256):
        parser.error("只读预览不能使用备份引用")
    if args.database_name and not re.fullmatch(r"[A-Za-z0-9_]+", args.database_name):
        parser.error("--database-name 格式不正确")
    if args.operator_id:
        try:
            args.operator_id = UUID(args.operator_id)
        except ValueError:
            parser.error("--operator-id 必须是 UUID")
    return args


def _verify_backup(args: argparse.Namespace) -> dict[str, str] | None:
    if not args.apply:
        return None
    backup_path = Path(args.backup_reference)
    if backup_path.is_symlink() or not backup_path.is_file():
        raise RuntimeError(f"修复前备份不存在或不是普通文件：{backup_path}")
    from validate_backup import validate as validate_backup

    reason = validate_backup(backup_path)
    if reason:
        raise RuntimeError(f"修复前备份校验失败：{reason}")
    with backup_path.open("rb") as source:
        actual_sha256 = hashlib.file_digest(source, "sha256").hexdigest()
    if actual_sha256.lower() != args.backup_sha256.lower():
        raise RuntimeError("修复前备份 SHA-256 不匹配，停止写入")
    return {"path": str(backup_path.resolve()), "sha256": actual_sha256}


async def _run(args: argparse.Namespace) -> dict:
    from sqlalchemy import or_, select
    from sqlalchemy.engine import make_url

    from app.core.config import settings

    if args.database_name:
        settings.DATABASE_URL = make_url(settings.DATABASE_URL).set(
            database=args.database_name
        ).render_as_string(hide_password=False)

    from app.core.database import AsyncSessionLocal
    from app.models.business_document import (
        BusinessDocument,
        BusinessDocumentItem,
        BusinessDocumentStatusLog,
        BusinessDocumentVersion,
    )
    from app.models.finance_category import FinanceCategory  # noqa: F401
    from app.models.operation_log import OperationLog
    from app.models.task import DesignTask, InstallationTask, ProductionTask
    from app.models.task_item_status_log import TaskItemStatusLog
    from app.models.task_order_item_link import TaskOrderItemLink
    from app.services.operation_log_service import log_operation
    from app.services.task_service import reconcile_order_execution_stage

    task_specs = (
        ("design", DesignTask, "design_no", "D20260707-8001", "confirmed"),
        ("production", ProductionTask, "production_no", "P20260707-8001", "completed"),
        ("installation", InstallationTask, "installation_no", "I20260707-8001", "completed"),
    )
    backup = _verify_backup(args)
    report: dict = {
        "repair_key": REPAIR_KEY,
        "order_no": ORDER_NO,
        "mode": "apply" if args.apply else "dry_run",
        "database_name": make_url(settings.DATABASE_URL).database,
        "inserted_links": [],
    }

    async with AsyncSessionLocal() as db:
        async with db.begin():
            order_result = await db.execute(
                select(BusinessDocument)
                .where(
                    BusinessDocument.doc_no == ORDER_NO,
                    BusinessDocument.doc_type == "order",
                )
                .with_for_update()
            )
            order = order_result.scalar_one_or_none()
            if not order:
                raise RuntimeError(f"订单不存在：{ORDER_NO}")
            if order.status not in {"designing", "completed"}:
                raise RuntimeError(f"订单状态已变化，停止修复：{order.status}")

            status_logs = list((await db.execute(
                select(BusinessDocumentStatusLog)
                .where(BusinessDocumentStatusLog.document_id == order.id)
                .order_by(BusinessDocumentStatusLog.operated_at)
                .with_for_update()
            )).scalars().all())
            reopen = next((
                row for row in reversed(status_logs)
                if row.from_status == "completed"
                and row.to_status == "designing"
                and row.reason == "订单有新增执行范围，原完成记录保留"
            ), None)
            if not reopen:
                raise RuntimeError("未找到订单新增执行范围的状态日志，停止修复")
            prior_completion = next((
                row for row in reversed(status_logs)
                if row.to_status == "completed"
                and row.operated_at < reopen.operated_at
            ), None)
            if not prior_completion:
                raise RuntimeError("未找到新增执行范围之前的订单完成日志，停止修复")

            item_result = await db.execute(
                select(BusinessDocumentItem)
                .where(
                    BusinessDocumentItem.document_id == order.id,
                    BusinessDocumentItem.lifecycle_status == "active",
                )
                .order_by(BusinessDocumentItem.sort_order, BusinessDocumentItem.created_at)
                .with_for_update()
            )
            active_items = list(item_result.scalars().all())
            items_by_name: dict[str, list[BusinessDocumentItem]] = {}
            for item in active_items:
                items_by_name.setdefault(item.item_name, []).append(item)
            if any(len(items_by_name.get(name, [])) != 1 for name in (TARGET_ITEM_NAME, FOLLOWUP_ITEM_NAME)):
                raise RuntimeError("当前有效明细名称或数量与核验记录不符，停止修复")
            target_item = items_by_name[TARGET_ITEM_NAME][0]
            followup_item = items_by_name[FOLLOWUP_ITEM_NAME][0]
            if (
                target_item.created_at > prior_completion.operated_at
                or followup_item.created_at > prior_completion.operated_at
            ):
                raise RuntimeError("原始明细在订单完成后才创建，不能继承旧完成事实")

            versions = list((await db.execute(
                select(BusinessDocumentVersion)
                .where(
                    BusinessDocumentVersion.document_id == order.id,
                    BusinessDocumentVersion.created_at <= reopen.operated_at,
                )
                .order_by(BusinessDocumentVersion.created_at.desc())
            )).scalars().all())
            historical_items: dict[str, dict] = {}
            historical_version_no = None
            for version in versions:
                before_items = ((version.snapshot or {}).get("before") or {}).get("items") or []
                candidate = {
                    str(row.get("id")): row
                    for row in before_items
                    if row.get("id") and row.get("lifecycle_status", "active") == "active"
                }
                target_snapshot = candidate.get(str(target_item.id))
                followup_snapshot = candidate.get(str(followup_item.id))
                if (
                    target_snapshot
                    and target_snapshot.get("item_name") == TARGET_ITEM_NAME
                    and followup_snapshot
                    and followup_snapshot.get("item_name") == FOLLOWUP_ITEM_NAME
                ):
                    historical_items = candidate
                    historical_version_no = version.version_no
                    break
            if not historical_items:
                raise RuntimeError("找不到订单重开前同时包含两条原始明细的版本快照，停止修复")

            tasks: dict[str, object] = {}
            for kind, model, number_field, task_no, expected_status in task_specs:
                task_result = await db.execute(
                    select(model)
                    .where(
                        model.document_id == order.id,
                        getattr(model, number_field) == task_no,
                    )
                    .with_for_update()
                )
                task = task_result.scalar_one_or_none()
                if not task:
                    raise RuntimeError(f"缺少历史{kind}任务：{task_no}")
                if task.status != expected_status or task.order_item_id is not None:
                    raise RuntimeError(f"历史任务状态或范围已变化：{task_no} / {task.status}")
                if task.scope_status not in (None, "active"):
                    raise RuntimeError(f"历史任务范围已关闭：{task_no} / {task.scope_status}")
                tasks[kind] = task

            all_task_ids = [task.id for task in tasks.values()]
            existing_result = await db.execute(
                select(TaskOrderItemLink)
                .where(TaskOrderItemLink.task_id.in_(all_task_ids))
                .with_for_update()
            )
            existing_links = list(existing_result.scalars().all())

            def active_link(link: TaskOrderItemLink) -> bool:
                return link.link_status in (None, "active")

            # The follow-up work for 展板 must remain attached to its current
            # tasks; this repair only fills the missing old scope for 亚克力盒子.
            for kind in ("production", "installation"):
                task = tasks[kind]
                board_link = next((
                    row for row in existing_links
                    if row.task_type == kind
                    and row.task_id == task.id
                    and row.order_item_id == followup_item.id
                    and active_link(row)
                ), None)
                if not board_link or board_link.item_status != "completed":
                    raise RuntimeError(f"{kind} 展板后续任务关联不符合预期")
                completion_event = (await db.execute(
                    select(TaskItemStatusLog.id)
                    .where(
                        TaskItemStatusLog.task_type == kind,
                        TaskItemStatusLog.task_id == task.id,
                        TaskItemStatusLog.order_item_id == followup_item.id,
                        TaskItemStatusLog.to_status == "completed",
                        TaskItemStatusLog.operated_at >= reopen.operated_at,
                    )
                    .limit(1)
                )).scalar_one_or_none()
                if not completion_event:
                    raise RuntimeError(f"缺少 {kind} 展板后续完成事件")

            design_followup = (await db.execute(
                select(DesignTask)
                .where(
                    DesignTask.document_id == order.id,
                    DesignTask.design_no == "D20261202-0006",
                )
                .with_for_update()
            )).scalar_one_or_none()
            design_followup_links = list((await db.execute(
                select(TaskOrderItemLink)
                .where(
                    TaskOrderItemLink.task_type == "design",
                    TaskOrderItemLink.task_id == design_followup.id if design_followup else False,
                )
                .with_for_update()
            )).scalars().all()) if design_followup else []
            design_followup_link = next((
                row for row in design_followup_links
                if row.order_item_id == followup_item.id and active_link(row)
            ), None)
            if (
                not design_followup
                or design_followup.status not in {"confirmed", "completed"}
                or not design_followup_link
                or design_followup_link.item_status not in {"confirmed", "completed"}
            ):
                raise RuntimeError("展板设计后续任务不符合预期")

            # Do not overwrite or duplicate any existing active work scope.
            for kind, model, *_ in task_specs:
                task_rows = list((await db.execute(
                    select(model.id, model.order_item_id).where(model.document_id == order.id)
                )).all())
                if any(item_id == target_item.id for _, item_id in task_rows):
                    raise RuntimeError(f"{kind} 阶段已有直接关联到亚克力盒子的任务")
                task_ids_for_kind = [task_id for task_id, _ in task_rows]
                active_other = list((await db.execute(
                    select(TaskOrderItemLink)
                    .where(
                        TaskOrderItemLink.task_type == kind,
                        TaskOrderItemLink.task_id.in_(task_ids_for_kind),
                        TaskOrderItemLink.order_item_id == target_item.id,
                        or_(
                            TaskOrderItemLink.link_status == "active",
                            TaskOrderItemLink.link_status.is_(None),
                        ),
                    )
                    .with_for_update()
                )).scalars().all()) if task_ids_for_kind else []
                for row in active_other:
                    expected_task = tasks[kind]
                    if (
                        row.task_id != expected_task.id
                        or row.item_status != expected_task.status
                        or int(row.item_progress_pct or 0) != 100
                        or (row.scope_snapshot or {}).get("repair_key") != REPAIR_KEY
                    ):
                        raise RuntimeError(f"{kind} 阶段已有其它有效任务关联亚克力盒子")

            link_plan = []
            next_position_by_task = {
                task.id: max((row.position for row in existing_links if row.task_id == task.id), default=-1) + 1
                for task in tasks.values()
            }

            def queue_link(
                *,
                kind: str,
                task_no: str,
                task,
                item: BusinessDocumentItem,
                status: str,
                link_status: str,
                removed_at=None,
                removed_by=None,
                removed_reason=None,
            ) -> None:
                same_item_rows = [
                    row for row in existing_links
                    if row.task_type == kind
                    and row.task_id == task.id
                    and row.order_item_id == item.id
                ]
                if len(same_item_rows) > 1:
                    raise RuntimeError(f"发现重复的任务明细关联：{task_no} / {item.item_name}")
                if same_item_rows:
                    existing = same_item_rows[0]
                    matches = (
                        (active_link(existing) if link_status == "active" else not active_link(existing))
                        and existing.item_status == status
                        and int(existing.item_progress_pct or 0) == 100
                        and (existing.scope_snapshot or {}).get("repair_key") == REPAIR_KEY
                    )
                    if link_status == "removed":
                        matches = matches and existing.removed_reason == removed_reason
                    if not matches:
                        raise RuntimeError(f"已存在不匹配的历史范围关联：{task_no} / {item.item_name}")
                    return
                link_plan.append({
                    "task_type": kind,
                    "task_no": task_no,
                    "task_id": task.id,
                    "order_item_id": item.id,
                    "item_name": item.item_name,
                    "status": status,
                    "link_status": link_status,
                    "position": next_position_by_task[task.id],
                    "removed_at": removed_at,
                    "removed_by": removed_by,
                    "removed_reason": removed_reason,
                })
                next_position_by_task[task.id] += 1

            for kind, _, _, task_no, expected_status in task_specs:
                queue_link(
                    kind=kind,
                    task_no=task_no,
                    task=tasks[kind],
                    item=target_item,
                    status=expected_status,
                    link_status="active",
                )

            queue_link(
                kind="design",
                task_no="D20260707-8001",
                task=tasks["design"],
                item=followup_item,
                status="confirmed",
                link_status="removed",
                removed_at=reopen.operated_at,
                removed_by=reopen.operated_by,
                removed_reason=reopen.reason,
            )

            prior_repair_logs = list((await db.execute(
                select(OperationLog)
                .where(
                    OperationLog.object_type == "order",
                    OperationLog.object_id == order.id,
                    OperationLog.action == "data_repair",
                )
                .order_by(OperationLog.created_at.desc())
            )).scalars().all())
            repair_already_audited = any(
                (row.after_data or {}).get("repair_key") == REPAIR_KEY
                for row in prior_repair_logs
            )

            report.update({
                "current_order_status": order.status,
                "historical_order_completed_at": prior_completion.operated_at.isoformat(),
                "reopened_at": reopen.operated_at.isoformat(),
                "target_item": {"id": str(target_item.id), "name": target_item.item_name, "quantity": str(target_item.quantity)},
                "followup_item": {"id": str(followup_item.id), "name": followup_item.item_name},
                "source_version_no": historical_version_no,
                "links_to_insert": [
                    {key: value for key, value in row.items() if key != "task_id"}
                    for row in link_plan
                ],
                "expected_order_status_after_apply": "completed",
                "backup_reference": backup,
            })

            if not args.apply:
                return report

            before_status = order.status
            historical_snapshots = {
                str(target_item.id): historical_items[str(target_item.id)],
                str(followup_item.id): historical_items[str(followup_item.id)],
            }
            for plan in link_plan:
                task = tasks[plan["task_type"]]
                snapshot = dict(historical_snapshots[str(plan["order_item_id"])])
                snapshot.update({
                    "task_origin": "legacy_order_completion_backfill",
                    "repair_key": REPAIR_KEY,
                    "historical_order_completed_at": prior_completion.operated_at.isoformat(),
                    "item_completion_time": "unknown",
                })
                link = TaskOrderItemLink(
                    task_type=plan["task_type"],
                    task_id=task.id,
                    order_item_id=plan["order_item_id"],
                    position=plan["position"],
                    item_status=plan["status"],
                    item_progress_pct=100,
                    item_completed_at=None,
                    scope_snapshot=snapshot,
                    link_status=plan["link_status"],
                    removed_at=plan.get("removed_at"),
                    removed_by=plan.get("removed_by"),
                    removed_reason=plan.get("removed_reason"),
                )
                db.add(link)
                await db.flush()
                plan["link_id"] = str(link.id)
                report["inserted_links"].append({
                    "task_type": plan["task_type"],
                    "task_no": plan["task_no"],
                    "order_item_id": str(plan["order_item_id"]),
                    "item_name": historical_snapshots[str(plan["order_item_id"])].get("item_name"),
                    "link_id": str(link.id),
                    "status": plan["status"],
                    "link_status": plan["link_status"],
                })

            await reconcile_order_execution_stage(db, order.id, args.operator_id)
            await db.flush()
            if order.status != "completed":
                raise RuntimeError(
                    f"范围已校验但订单阶段没有到达预期完成状态：{order.status}；事务已回滚"
                )
            if link_plan or before_status != order.status or not repair_already_audited:
                await log_operation(
                    db,
                    args.operator_id,
                    args.operator_name,
                    "order",
                    order.id,
                    "data_repair",
                    before_data={
                        "repair_key": REPAIR_KEY,
                        "status": before_status,
                        "missing_item": target_item.item_name,
                    },
                    after_data={
                        "repair_key": REPAIR_KEY,
                        "backup_reference": backup,
                        "inserted_links": report["inserted_links"],
                        "status": order.status,
                        "status_reconciled_by_service": True,
                    },
                )
            report["order_status_after"] = order.status
            report["status_log_reason"] = "历史任务范围补录后，系统同步订单执行阶段"

    return report


def main() -> int:
    args = _parse_args()
    try:
        report = asyncio.run(_run(args))
    except Exception as exc:
        print(json.dumps({"error": str(exc), "mode": "apply" if args.apply else "dry_run"}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
