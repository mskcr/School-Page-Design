from __future__ import annotations
from datetime import datetime, date
from enum import Enum
from typing import Optional

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from . import db, login_manager


class Role(str, Enum):
    DOCTOR = "doctor"
    ASSISTANT = "assistant"
    NURSE = "nurse"


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

    schedules = db.relationship("Schedule", backref="owner", lazy=True)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


@login_manager.user_loader
def load_user(user_id: str) -> Optional[User]:
    return db.session.get(User, int(user_id))


class StaffMember(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.Enum(Role), nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)

    leaves = db.relationship("Leave", backref="staff", lazy=True, cascade="all, delete-orphan")
    assignments = db.relationship(
        "ShiftAssignment", backref="staff", lazy=True, cascade="all, delete-orphan"
    )


class Leave(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    staff_id = db.Column(db.Integer, db.ForeignKey("staff_member.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)

    __table_args__ = (db.UniqueConstraint("staff_id", "date", name="uq_leave_staff_date"),)


class ShiftType(str, Enum):
    H8 = "h8"
    H12 = "h12"
    H24 = "h24"


class Schedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)
    shift_type = db.Column(db.Enum(ShiftType), nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    requirements = db.relationship(
        "ShiftRequirement", backref="schedule", lazy=True, cascade="all, delete-orphan"
    )
    assignments = db.relationship(
        "ShiftAssignment", backref="schedule", lazy=True, cascade="all, delete-orphan"
    )

    __table_args__ = (db.UniqueConstraint("user_id", "year", "month", name="uq_schedule_user_month"),)


class ShiftRequirement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    schedule_id = db.Column(db.Integer, db.ForeignKey("schedule.id"), nullable=False)
    role = db.Column(db.Enum(Role), nullable=False)
    per_shift = db.Column(db.Integer, nullable=False, default=1)

    __table_args__ = (db.UniqueConstraint("schedule_id", "role", name="uq_require_role"),)


class ShiftAssignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    schedule_id = db.Column(db.Integer, db.ForeignKey("schedule.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    slot = db.Column(db.String(20), nullable=False)  # e.g., day/night for 12h, morning/afternoon/night for 8h, full for 24h
    staff_id = db.Column(db.Integer, db.ForeignKey("staff_member.id"), nullable=False)
    role = db.Column(db.Enum(Role), nullable=False)

    __table_args__ = (
        db.UniqueConstraint("schedule_id", "date", "slot", "staff_id", name="uq_unique_assign"),
    )


class SchedulingConfig(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    min_rest_after_24h_days = db.Column(db.Integer, nullable=False, default=1)
    max_consecutive_days = db.Column(db.Integer, nullable=True)  # optional cap

    __table_args__ = (db.UniqueConstraint("user_id", name="uq_sched_config_user"),)
