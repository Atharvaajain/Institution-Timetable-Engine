"""Realistic demo institution: two unaligned shifts, lab sub-batches, cross-shift faculty and an open elective."""

import datetime as dt
import random

from django.db import transaction

from apps.accounts.models import Role, User
from apps.tenancy.models import Institution

from . import models as m

FIRST = ["Aarav", "Diya", "Ishaan", "Kavya", "Rohan", "Ananya", "Vikram", "Meera", "Arjun", "Sneha", "Karan", "Pooja",
         "Rahul", "Nisha", "Aditya", "Priya", "Siddharth", "Lakshmi", "Varun", "Neha", "Harish", "Gayatri", "Manoj", "Tara"]
LAST = ["Sharma", "Iyer", "Reddy", "Nair", "Gupta", "Menon", "Rao", "Patel", "Das", "Kulkarni", "Joshi", "Bose"]


@transaction.atomic
def create_demo_institution(code="demo", name="Demo Institute of Technology", admin_email="admin@demo.edu",
                            admin_password="demo-pass-2026", n_batches=4, seed=7):
    rnd = random.Random(seed)
    inst = Institution.objects.create(name=name, code=code)
    ik = {"institution": inst}
    admin = User.objects.create_user(admin_email, admin_password, full_name="Academic Coordinator", role=Role.ADMIN,
                                     institution=inst)
    eng = m.Department.objects.create(name="School of Engineering", code="ENG", **ik)
    cse = m.Department.objects.create(name="Computer Science & Engineering", code="CSE", parent=eng, **ik)
    ece = m.Department.objects.create(name="Electronics & Communication", code="ECE", parent=eng, **ik)
    sci = m.Department.objects.create(name="Applied Sciences", code="SCI", **ik)
    depts = [cse, ece]
    programs = [m.Program.objects.create(department=d, name=f"B.Tech {d.code}", code=f"BT-{d.code}", **ik) for d in depts]

    rooms = [m.Room.objects.create(name=f"Lecture Hall {101 + i}", code=f"LH-{101 + i}", building="Main Block",
                                   floor=str(1 + i // 4), capacity=70, features=["projector"], **ik)
             for i in range(n_batches + 2)]
    for i in range(n_batches // 2 + 2):
        m.Room.objects.create(name=f"Computer Lab {i + 1}", code=f"CL-{i + 1}", building="Tech Block", floor="2",
                              room_type=m.RoomType.LAB, capacity=36, features=["computers", "projector"], **ik)
    m.Room.objects.create(name="Seminar Hall", code="SH-1", building="Main Block", room_type=m.RoomType.SEMINAR,
                          capacity=150, features=["projector", "audio"], **ik)

    faculty = []
    for i in range(n_batches * 2 + 3):
        f = m.Faculty.objects.create(
            employee_code=f"EMP{1001 + i}", full_name=f"Dr. {FIRST[i % len(FIRST)]} {LAST[i % len(LAST)]}",
            email=f"faculty{i + 1}@{code}.edu", department=depts[i % 2] if i % 5 else sci,
            designation=rnd.choice(["Professor", "Associate Professor", "Assistant Professor"]),
            max_periods_per_day=6, max_periods_per_week=24, max_consecutive=3, **ik)
        if rnd.random() < 0.3:
            m.FacultyAvailability.objects.create(faculty=f, weekday=rnd.randint(1, 5), start_min=8 * 60, end_min=12 * 60,
                                                 kind="UNAVAILABLE", note="Research committee", **ik)
        if rnd.random() < 0.3:
            m.FacultyAvailability.objects.create(faculty=f, weekday=rnd.randint(1, 5), start_min=14 * 60, end_min=17 * 60,
                                                 kind="AVOID", **ik)
        faculty.append(f)

    today = dt.date.today()
    term = m.Term.objects.create(name=f"Odd Semester {today.year}", start_date=today - dt.timedelta(days=30),
                                 end_date=today + dt.timedelta(days=120), is_current=True, **ik)
    morning = m.Shift.objects.create(term=term, name="Morning", start_time=dt.time(8, 0), period_minutes=50,
                                     periods_per_day=7, working_days=[1, 2, 3, 4, 5, 6],
                                     breaks=[{"after_period": 2, "minutes": 10, "label": "Tea"},
                                             {"after_period": 4, "minutes": 40, "label": "Lunch"}],
                                     day_periods={"6": 4}, **ik)
    day = m.Shift.objects.create(term=term, name="Day", start_time=dt.time(9, 30), period_minutes=55, periods_per_day=6,
                                 working_days=[1, 2, 3, 4, 5], breaks=[{"after_period": 3, "minutes": 45, "label": "Lunch"}],
                                 **ik)
    fi = 0

    def next_faculty():
        nonlocal fi
        fi += 1
        return faculty[fi % len(faculty)]

    batches = []
    for b in range(n_batches):
        dept, prog = depts[b % 2], programs[b % 2]
        sem = 3 + 2 * (b // 2 % 2)
        batch = m.Batch.objects.create(term=term, program=prog, department=dept, name=f"{dept.code} Sem {sem} - {chr(65 + b // 4)}",
                                       code=f"{dept.code}{sem}{chr(65 + b // 4)}{b}", semester=sem, section=chr(65 + b // 4),
                                       strength=60, shift=morning if b % 2 == 0 else day, home_room=rooms[b], **ik)
        subs = [m.Batch.objects.create(term=term, parent=batch, department=dept, name=f"{batch.name} / G{j + 1}",
                                       code=f"{batch.code}-G{j + 1}", strength=30, **ik) for j in range(2)]
        batches.append(batch)
        for c in range(5):
            course = m.Course.objects.create(department=dept, code=f"{dept.code}{sem}0{c + 1}-{b}",
                                             name=f"{['Data Structures', 'Signals', 'Discrete Maths', 'Networks', 'Databases', 'Microprocessors'][(b + c) % 6]} {sem}",
                                             credits=3, lecture_hours=3, **ik)
            a = m.TeachingAssignment.objects.create(term=term, course=course, kind="LECTURE", sessions_per_week=3, **ik)
            a.batches.set([batch])
            a.faculty.set([next_faculty()])
        for lab in range(2):
            course = m.Course.objects.create(department=dept, code=f"{dept.code}{sem}L{lab + 1}-{b}",
                                             name=f"{['Programming', 'Electronics', 'Systems'][(b + lab) % 3]} Lab {sem}",
                                             credits=1.5, lecture_hours=0, lab_hours=2, **ik)
            for sub in subs:
                a = m.TeachingAssignment.objects.create(term=term, course=course, kind="LAB", sessions_per_week=1,
                                                        periods_per_session=2, room_type="LAB",
                                                        required_features=["computers"], **ik)
                a.batches.set([sub])
                a.faculty.set([next_faculty()])
    if n_batches >= 3:
        eg = m.ElectiveGroup.objects.create(term=term, name="Open Elective I", **ik)
        eg.batches.set([batches[0], batches[2]])
        for title in ("Artificial Intelligence", "Entrepreneurship"):
            course = m.Course.objects.create(code=f"OE-{title[:3].upper()}", name=title, credits=2, lecture_hours=2, **ik)
            a = m.TeachingAssignment.objects.create(term=term, course=course, kind="LECTURE", sessions_per_week=2,
                                                    elective_group=eg, student_count=60, **ik)
            a.batches.set([batches[0], batches[2]])
            a.faculty.set([next_faculty()])
    return {"institution": inst, "admin": admin, "term": term}
