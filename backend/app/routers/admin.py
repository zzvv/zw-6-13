from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_
from datetime import datetime, timedelta, date
from typing import List, Optional
from app.core.database import get_db
from app.dependencies import require_role
from app.models import User, WorkerProfile, ServiceCategory, Service, Order, WorkerSchedule
from app.schemas import CategoryBase, CategoryOut, ServiceBase, ServiceOut, StatsOut, WorkerAvailabilityOut, ScheduleConflictOut

router = APIRouter(prefix="/admin", tags=["Admin"])


def parse_time_str(time_str: str) -> tuple:
    parts = time_str.split(":")
    return int(parts[0]), int(parts[1])


def get_order_time_range(order: Order, service: Service) -> tuple:
    start_dt = order.service_date
    duration_minutes = service.duration if service and service.duration else 60
    end_dt = start_dt + timedelta(minutes=duration_minutes)
    return start_dt, end_dt


def check_schedule_conflict(db: Session, worker_id: int, order: Order, service: Service) -> dict:
    start_dt, end_dt = get_order_time_range(order, service)
    target_date = start_dt.date()

    schedules = db.query(WorkerSchedule).filter(
        WorkerSchedule.worker_id == worker_id,
        func.date(WorkerSchedule.work_date) == target_date
    ).all()

    active_statuses = ["assigned", "accepted", "in_service"]
    conflicting_orders = []
    all_worker_orders = db.query(Order).filter(
        Order.worker_id == worker_id,
        Order.status.in_(active_statuses),
        Order.id != order.id
    ).all()

    for wo in all_worker_orders:
        wo_service = db.query(Service).filter(Service.id == wo.service_id).first()
        wo_start, wo_end = get_order_time_range(wo, wo_service)
        if start_dt < wo_end and end_dt > wo_start:
            conflicting_orders.append(wo)

    if conflicting_orders:
        times = []
        for co in conflicting_orders:
            co_svc = db.query(Service).filter(Service.id == co.service_id).first()
            co_start, co_end = get_order_time_range(co, co_svc)
            times.append(f"{co_start.strftime('%H:%M')}-{co_end.strftime('%H:%M')}")
        return {
            "has_conflict": True,
            "conflict_type": "order_overlap",
            "message": f"该家政人员已有其他订单排班冲突: {', '.join(times)}",
            "schedules": schedules,
            "conflicting_orders": conflicting_orders
        }

    overlapping_unavailable = []
    covering_available = []
    available_schedules = []

    for s in schedules:
        s_h, s_m = parse_time_str(s.start_time)
        e_h, e_m = parse_time_str(s.end_time)
        sched_start = datetime.combine(target_date, datetime.min.time()).replace(hour=s_h, minute=s_m)
        sched_end = datetime.combine(target_date, datetime.min.time()).replace(hour=e_h, minute=e_m)

        if not s.is_available:
            if start_dt < sched_end and end_dt > sched_start:
                overlapping_unavailable.append(s)
        else:
            available_schedules.append(s)
            if start_dt >= sched_start and end_dt <= sched_end:
                covering_available.append(s)

    if overlapping_unavailable:
        times = []
        for us in overlapping_unavailable:
            times.append(f"{us.start_time}-{us.end_time}")
        return {
            "has_conflict": True,
            "conflict_type": "unavailable",
            "message": f"该家政人员在该时间段已标记为不可用（休息）: {', '.join(times)}",
            "schedules": schedules,
            "conflicting_orders": conflicting_orders
        }

    if schedules:
        if not covering_available:
            if available_schedules:
                times = []
                for s in available_schedules:
                    times.append(f"{s.start_time}-{s.end_time}")
                return {
                    "has_conflict": True,
                    "conflict_type": "out_of_range",
                    "message": f"订单服务时间不在家政人员可用工作时间段内，可用时间: {', '.join(times)}",
                    "schedules": schedules,
                    "conflicting_orders": conflicting_orders
                }
            else:
                return {
                    "has_conflict": True,
                    "conflict_type": "unavailable",
                    "message": "该家政人员当天无可用排班时段",
                    "schedules": schedules,
                    "conflicting_orders": conflicting_orders
                }

    return {
        "has_conflict": False,
        "conflict_type": None,
        "message": "该家政人员在该时间段可用",
        "schedules": schedules,
        "conflicting_orders": conflicting_orders
    }

@router.get("/stats", response_model=StatsOut)
def stats(db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    today = datetime.now().date()
    return {
        "customer_count": db.query(User).filter(User.role == "customer").count(),
        "worker_count": db.query(User).filter(User.role == "worker").count(),
        "order_count": db.query(Order).count(),
        "today_orders": db.query(Order).filter(func.date(Order.created_at) == today).count(),
        "pending_orders": db.query(Order).filter(Order.status == "pending").count(),
        "completed_orders": db.query(Order).filter(Order.status == "completed").count()
    }

@router.get("/users", response_model=List[dict])
def list_users(role: str = None, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    q = db.query(User)
    if role:
        q = q.filter(User.role == role)
    users = q.order_by(User.created_at.desc()).all()
    return [{"id": u.id, "username": u.username, "real_name": u.real_name, "phone": u.phone, "role": u.role, "is_active": u.is_active, "created_at": u.created_at} for u in users]

@router.get("/workers/pending", response_model=List[dict])
def pending_workers(db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    rows = db.query(User, WorkerProfile).join(WorkerProfile, User.id == WorkerProfile.user_id).filter(WorkerProfile.status == "pending").all()
    return [{"id": u.id, "username": u.username, "real_name": u.real_name, "phone": u.phone, "profile": p} for u, p in rows]

@router.post("/workers/{wid}/approve", response_model=dict)
def approve_worker(wid: int, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    p = db.query(WorkerProfile).filter(WorkerProfile.user_id == wid).first()
    if not p:
        raise HTTPException(status_code=404, detail="Worker not found")
    p.status = "approved"
    db.commit()
    return {"message": "Approved"}

@router.post("/workers/{wid}/reject", response_model=dict)
def reject_worker(wid: int, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    p = db.query(WorkerProfile).filter(WorkerProfile.user_id == wid).first()
    if not p:
        raise HTTPException(status_code=404, detail="Worker not found")
    p.status = "rejected"
    db.commit()
    return {"message": "Rejected"}

@router.get("/orders", response_model=List[dict])
def list_orders(status: str = None, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    q = db.query(Order)
    if status:
        q = q.filter(Order.status == status)
    orders = q.order_by(Order.created_at.desc()).all()
    return [{"id": o.id, "order_no": o.order_no, "status": o.status, "address": o.address, "service_date": o.service_date, "created_at": o.created_at, "customer_id": o.customer_id, "worker_id": o.worker_id} for o in orders]

@router.get("/orders/{oid}/worker-availability", response_model=List[WorkerAvailabilityOut])
def check_workers_availability(oid: int, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    order = db.query(Order).filter(Order.id == oid).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    service = db.query(Service).filter(Service.id == order.service_id).first()

    workers = db.query(User).filter(User.role == "worker", User.is_active == True).all()
    result = []
    for w in workers:
        profile = db.query(WorkerProfile).filter(WorkerProfile.user_id == w.id).first()
        if profile and profile.status != "approved":
            continue
        conflict = check_schedule_conflict(db, w.id, order, service)
        result.append({
            "worker_id": w.id,
            "worker_name": w.real_name or w.username,
            "has_conflict": conflict["has_conflict"],
            "conflict_type": conflict["conflict_type"],
            "message": conflict["message"],
            "schedules": conflict["schedules"],
            "conflicting_orders": conflict["conflicting_orders"]
        })
    return result


@router.post("/orders/{oid}/assign", response_model=dict)
def assign_order(oid: int, worker_id: int, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    order = db.query(Order).filter(Order.id == oid).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    service = db.query(Service).filter(Service.id == order.service_id).first()

    conflict = check_schedule_conflict(db, worker_id, order, service)
    if conflict["has_conflict"]:
        raise HTTPException(status_code=400, detail=conflict["message"])

    order.worker_id = worker_id
    order.status = "assigned"
    db.commit()
    return {"message": "Assigned"}

@router.post("/categories", response_model=CategoryOut)
def create_category(data: CategoryBase, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    c = ServiceCategory(name=data.name, description=data.description, icon=data.icon, sort_order=data.sort_order)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c

@router.put("/categories/{cid}", response_model=CategoryOut)
def update_category(cid: int, data: CategoryBase, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    c = db.query(ServiceCategory).filter(ServiceCategory.id == cid).first()
    if not c:
        raise HTTPException(status_code=404, detail="Category not found")
    c.name = data.name
    c.description = data.description
    c.icon = data.icon
    c.sort_order = data.sort_order
    db.commit()
    db.refresh(c)
    return c

@router.post("/services", response_model=ServiceOut)
def create_service(data: ServiceBase, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    s = Service(category_id=data.category_id, name=data.name, description=data.description, price=data.price, unit=data.unit, duration=data.duration)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s

@router.put("/services/{sid}", response_model=ServiceOut)
def update_service(sid: int, data: ServiceBase, db: Session = Depends(get_db), _=Depends(require_role("admin"))):
    s = db.query(Service).filter(Service.id == sid).first()
    if not s:
        raise HTTPException(status_code=404, detail="Service not found")
    s.category_id = data.category_id
    s.name = data.name
    s.description = data.description
    s.price = data.price
    s.unit = data.unit
    s.duration = data.duration
    db.commit()
    db.refresh(s)
    return s
