from __future__ import annotations
from calendar import monthrange
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Tuple

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from wtforms import SelectField, IntegerField, SubmitField, TextAreaField, StringField
from wtforms.validators import DataRequired, NumberRange
from flask_wtf import FlaskForm

from . import db
from .models import StaffMember, Role, Schedule, ShiftRequirement, ShiftAssignment, ShiftType, Leave, SchedulingConfig


main_bp = Blueprint("main", __name__)


class StaffForm(FlaskForm):
    role = SelectField(
        "Rol", choices=[(r.value, r.name.title()) for r in Role], validators=[DataRequired()]
    )
    names = SelectField(
        "Toplu Ekle (Demo)",
        choices=[
            ("demo10-30-10", "10 Doktor, 30 Asistan, 10 Hemşire ekle")
        ],
    )
    submit = SubmitField("Ekle")


class RequirementForm(FlaskForm):
    year = IntegerField("Yıl", validators=[DataRequired(), NumberRange(min=2000, max=2100)], default=date.today().year)
    month = IntegerField("Ay", validators=[DataRequired(), NumberRange(min=1, max=12)], default=date.today().month)
    shift_type = SelectField(
        "Vardiya Tipi",
        choices=[(s.value, label) for s, label in [(ShiftType.H8, "8 saat"), (ShiftType.H12, "12 saat"), (ShiftType.H24, "24 saat")]],
        validators=[DataRequired()],
    )
    doctors = IntegerField("Doktor (vardiya başına)", validators=[DataRequired(), NumberRange(min=0, max=50)], default=1)
    assistants = IntegerField("Asistan (vardiya başına)", validators=[DataRequired(), NumberRange(min=0, max=200)], default=6)
    nurses = IntegerField("Hemşire (vardiya başına)", validators=[DataRequired(), NumberRange(min=0, max=200)], default=4)
    submit = SubmitField("Kaydet ve Çizelge Üret")


class ConfigForm(FlaskForm):
    min_rest_after_24h_days = IntegerField(
        "24 saat sonra dinlenme (gün)", validators=[DataRequired(), NumberRange(min=1, max=7)], default=1
    )
    max_consecutive_days = IntegerField(
        "Maks ardışık gün (opsiyonel)", validators=[NumberRange(min=1, max=14)], default=None
    )
    submit = SubmitField("Ayarları Kaydet")


class BulkStaffForm(FlaskForm):
    role = SelectField(
        "Rol", choices=[(r.value, r.name.title()) for r in Role], validators=[DataRequired()]
    )
    names_text = TextAreaField(
        "İsimler (satır veya virgülle ayrılmış)", validators=[DataRequired()]
    )
    submit = SubmitField("Personel Ekle")


class LeaveForm(FlaskForm):
    staff_id = SelectField("Personel", coerce=int, validators=[DataRequired()])
    dates = StringField("Tarihler (YYYY-MM-DD, virgülle ayırın)", validators=[DataRequired()])
    submit = SubmitField("İzin Ekle")


@main_bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("auth.login"))


@main_bp.route("/dashboard")
@login_required
def dashboard():
    staff = StaffMember.query.filter_by(user_id=current_user.id, active=True).all()
    schedules = Schedule.query.filter_by(user_id=current_user.id).order_by(Schedule.created_at.desc()).limit(6).all()
    return render_template("dashboard.html", staff=staff, schedules=schedules)


@main_bp.route("/staff/add_demo", methods=["POST"])
@login_required
def add_demo_staff():
    # 10 doctors, 30 assistants, 10 nurses
    def gen(prefix: str, n: int):
        for i in range(1, n + 1):
            yield f"{prefix} {i}"

    for name in gen("Doktor", 10):
        db.session.add(StaffMember(user_id=current_user.id, name=name, role=Role.DOCTOR))
    for name in gen("Asistan", 30):
        db.session.add(StaffMember(user_id=current_user.id, name=name, role=Role.ASSISTANT))
    for name in gen("Hemşire", 10):
        db.session.add(StaffMember(user_id=current_user.id, name=name, role=Role.NURSE))
    db.session.commit()
    flash("Demo personel eklendi", "success")
    return redirect(url_for("main.dashboard"))


@main_bp.route("/staff/delete/<int:staff_id>")
@login_required
def delete_staff(staff_id: int):
    s = StaffMember.query.filter_by(id=staff_id, user_id=current_user.id).first_or_404()
    db.session.delete(s)
    db.session.commit()
    flash("Silindi", "info")
    return redirect(url_for("main.dashboard"))


@main_bp.route("/requirements", methods=["GET", "POST"])
@login_required
def requirements():
    form = RequirementForm()
    cfg_form = ConfigForm()

    if form.validate_on_submit():
        year = int(form.year.data)
        month = int(form.month.data)

        # Ensure one schedule per month
        sched = (
            Schedule.query.filter_by(user_id=current_user.id, year=year, month=month)
            .first()
        )
        if not sched:
            sched = Schedule(user_id=current_user.id, year=year, month=month, shift_type=ShiftType(form.shift_type.data))
            db.session.add(sched)
            db.session.flush()
        else:
            # reset previous requirements/assignments
            ShiftRequirement.query.filter_by(schedule_id=sched.id).delete()
            ShiftAssignment.query.filter_by(schedule_id=sched.id).delete()
            sched.shift_type = ShiftType(form.shift_type.data)

        # Save requirements
        requirements = [
            (Role.DOCTOR, form.doctors.data),
            (Role.ASSISTANT, form.assistants.data),
            (Role.NURSE, form.nurses.data),
        ]
        for role, count in requirements:
            db.session.add(ShiftRequirement(schedule_id=sched.id, role=role, per_shift=count))

        # Save config
        cfg = SchedulingConfig.query.filter_by(user_id=current_user.id).first()
        if not cfg:
            cfg = SchedulingConfig(user_id=current_user.id)
            db.session.add(cfg)
        cfg.min_rest_after_24h_days = cfg_form.min_rest_after_24h_days.data or 1
        cfg.max_consecutive_days = cfg_form.max_consecutive_days.data

        db.session.commit()

        # Generate schedule
        generate_schedule(sched)
        flash("Çizelge oluşturuldu", "success")
        return redirect(url_for("main.view_schedule", schedule_id=sched.id))

    return render_template("requirements.html", form=form, cfg_form=cfg_form)


@main_bp.route("/schedule/<int:schedule_id>")
@login_required
def view_schedule(schedule_id: int):
    sched = Schedule.query.filter_by(id=schedule_id, user_id=current_user.id).first_or_404()
    reqs = {r.role: r.per_shift for r in sched.requirements}
    assigns = ShiftAssignment.query.filter_by(schedule_id=sched.id).all()
    by_date: Dict[date, List[ShiftAssignment]] = defaultdict(list)
    for a in assigns:
        by_date[a.date].append(a)
    # build ordered list of days
    _, days_in_month = monthrange(sched.year, sched.month)
    ordered_days = [date(sched.year, sched.month, d) for d in range(1, days_in_month + 1)]

    return render_template("schedule.html", sched=sched, reqs=reqs, ordered_days=ordered_days, by_date=by_date)


# ---------------- Staff Management -----------------
@main_bp.route("/staff", methods=["GET", "POST"])
@login_required
def staff_page():
    form = BulkStaffForm()
    staff = StaffMember.query.filter_by(user_id=current_user.id, active=True).order_by(StaffMember.role.asc(), StaffMember.name.asc()).all()

    # populate choices for safety (role choices already set)
    if form.validate_on_submit():
        raw = form.names_text.data
        parts = [p.strip() for p in raw.replace("\n", ",").split(",")]
        names = [p for p in parts if p]
        added = 0
        role = Role(form.role.data)
        for name in names:
            db.session.add(StaffMember(user_id=current_user.id, name=name, role=role))
            added += 1
        if added:
            db.session.commit()
            flash(f"{added} personel eklendi", "success")
        else:
            flash("Eklenecek isim bulunamadı", "warning")
        return redirect(url_for("main.staff_page"))

    return render_template("staff.html", form=form, staff=staff)


# ---------------- Leave Management -----------------
@main_bp.route("/leaves", methods=["GET", "POST"])
@login_required
def leaves_page():
    form = LeaveForm()
    staff = StaffMember.query.filter_by(user_id=current_user.id, active=True).order_by(StaffMember.name.asc()).all()
    form.staff_id.choices = [(s.id, f"{s.name} ({s.role.value})") for s in staff]

    if form.validate_on_submit():
        staff_id = form.staff_id.data
        dates_str = form.dates.data
        tokens = [t.strip() for t in dates_str.replace("\n", ",").split(",")]
        parsed_dates: list[date] = []
        errors = 0
        for t in tokens:
            if not t:
                continue
            try:
                parsed_dates.append(date.fromisoformat(t))
            except Exception:
                errors += 1
        if parsed_dates:
            # avoid duplicates
            existing = {lv.date for lv in Leave.query.filter_by(staff_id=staff_id).filter(Leave.date.in_(parsed_dates)).all()}
            to_add = [Leave(staff_id=staff_id, date=d) for d in parsed_dates if d not in existing]
            if to_add:
                db.session.bulk_save_objects(to_add)
                db.session.commit()
                flash(f"{len(to_add)} izin eklendi" + (f", {errors} hatalı tarih" if errors else ""), "success")
            else:
                flash("Yeni izin eklenmedi (muhtemelen mevcut)", "info")
        else:
            flash("Geçerli tarih bulunamadı", "warning")
        return redirect(url_for("main.leaves_page"))

    leaves = (
        Leave.query.join(StaffMember, Leave.staff_id == StaffMember.id)
        .filter(StaffMember.user_id == current_user.id)
        .order_by(Leave.date.desc())
        .all()
    )
    return render_template("leaves.html", form=form, leaves=leaves)


@main_bp.route("/leaves/delete/<int:leave_id>")
@login_required
def delete_leave(leave_id: int):
    lv = (
        Leave.query.join(StaffMember, Leave.staff_id == StaffMember.id)
        .filter(StaffMember.user_id == current_user.id, Leave.id == leave_id)
        .first_or_404()
    )
    db.session.delete(lv)
    db.session.commit()
    flash("İzin silindi", "info")
    return redirect(url_for("main.leaves_page"))


# ---------------- History -----------------
@main_bp.route("/history")
@login_required
def history():
    schedules = (
        Schedule.query.filter_by(user_id=current_user.id)
        .order_by(Schedule.year.desc(), Schedule.month.desc())
        .all()
    )
    return render_template("history.html", schedules=schedules)


# ---------------- Scheduling Engine -----------------
@dataclass
class StaffState:
    staff_id: int
    role: Role
    last_worked: date | None = None
    consecutive_days: int = 0
    rest_until: date | None = None


def generate_schedule(sched: Schedule) -> None:
    # Clear existing
    ShiftAssignment.query.filter_by(schedule_id=sched.id).delete()

    # Gather inputs
    staff_by_role: Dict[Role, List[StaffMember]] = {
        Role.DOCTOR: StaffMember.query.filter_by(user_id=sched.user_id, role=Role.DOCTOR, active=True).all(),
        Role.ASSISTANT: StaffMember.query.filter_by(user_id=sched.user_id, role=Role.ASSISTANT, active=True).all(),
        Role.NURSE: StaffMember.query.filter_by(user_id=sched.user_id, role=Role.NURSE, active=True).all(),
    }
    leave_map: Dict[int, set[date]] = defaultdict(set)
    for lv in Leave.query.join(StaffMember, Leave.staff_id == StaffMember.id).filter(StaffMember.user_id == sched.user_id).all():
        leave_map[lv.staff_id].add(lv.date)

    req_by_role: Dict[Role, int] = {r.role: r.per_shift for r in sched.requirements}

    # Determine shift slots per day
    if sched.shift_type == ShiftType.H24:
        slots = ["full"]
    elif sched.shift_type == ShiftType.H12:
        slots = ["day", "night"]
    else:
        slots = ["morning", "afternoon", "night"]

    # date range
    _, days_in_month = monthrange(sched.year, sched.month)
    days: List[date] = [date(sched.year, sched.month, d) for d in range(1, days_in_month + 1)]

    # Initialize rotating queues favoring least recently worked
    state_by_staff: Dict[int, StaffState] = {}
    queues: Dict[Role, deque[int]] = {}
    for role, members in staff_by_role.items():
        ids = [m.id for m in members]
        queues[role] = deque(ids)
        for m in members:
            state_by_staff[m.id] = StaffState(staff_id=m.id, role=role)

    cfg = SchedulingConfig.query.filter_by(user_id=sched.user_id).first()
    min_rest_after_24 = cfg.min_rest_after_24h_days if cfg else 1
    max_consec = cfg.max_consecutive_days if cfg and cfg.max_consecutive_days else None

    # Helper to check availability
    def is_available(staff_id: int, day: date, is_24h: bool) -> bool:
        st = state_by_staff[staff_id]
        if day in leave_map.get(staff_id, set()):
            return False
        if st.rest_until and day <= st.rest_until:
            return False
        if max_consec and st.consecutive_days >= max_consec and st.last_worked and st.last_worked == day - timedelta(days=1):
            return False
        return True

    assignments: List[ShiftAssignment] = []

    for day in days:
        is_24h_day = sched.shift_type == ShiftType.H24
        for role, need in req_by_role.items():
            selected_for_day_role: set[int] = set()
            for slot in slots:
                take = need
                attempts = 0
                while take > 0 and attempts < len(queues[role]) + 5:
                    attempts += 1
                    if not queues[role]:
                        break
                    staff_id = queues[role][0]
                    if staff_id in selected_for_day_role:
                        queues[role].rotate(-1)
                        continue
                    if is_available(staff_id, day, is_24h_day):
                        # assign
                        assignments.append(
                            ShiftAssignment(
                                schedule_id=sched.id,
                                date=day,
                                slot=slot,
                                staff_id=staff_id,
                                role=role,
                            )
                        )
                        selected_for_day_role.add(staff_id)
                        # update state
                        st = state_by_staff[staff_id]
                        if st.last_worked and st.last_worked == day - timedelta(days=1):
                            st.consecutive_days += 1
                        else:
                            st.consecutive_days = 1
                        st.last_worked = day
                        if is_24h_day:
                            st.rest_until = day + timedelta(days=min_rest_after_24)
                        queues[role].rotate(-1)
                        take -= 1
                    else:
                        queues[role].rotate(-1)

    db.session.bulk_save_objects(assignments)
    db.session.commit()
