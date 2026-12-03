from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.db_models import (
    ChapterDB,
    CurriculumRecordDB,
    UserDB,
    AssessmentAttemptDB,
    AttemptEvidenceDB,
    DiagnosticReportDB,
    ModuleCompletionDB,
    PracticeAttemptDB,
    TeacherInterventionDB,
)
from app.models.schemas import (
    ModuleCompletionRequest,
    PracticeAttemptRequest,
    TeacherInterventionRequest,
)
from app.services.diagnostic_generator import generate_diagnostic_questions
from app.data.seed_data import CONCEPTS_DB, LEARNING_MODULES_DB

platform_router = APIRouter()


@platform_router.get("/onboarding/options")
def get_onboarding_options(
    grade: int = Query(6),
    subject: str = Query("Mathematics"),
    db: Session = Depends(get_db),
):
    """
    Returns dynamic chapters and student-friendly concept topics for the selected grade and subject.
    CIG internals and graph edges remain hidden from the student UI.
    """
    chapters = (
        db.query(ChapterDB)
        .filter(
            ChapterDB.class_level == grade,
            ChapterDB.subject.ilike(f"%{subject}%"),
        )
        .order_by(ChapterDB.number.asc())
        .all()
    )

    # If a grade doesn't have chapters yet in DB, provide sensible fallback list from any grade of that subject
    if not chapters:
        chapters = (
            db.query(ChapterDB)
            .filter(ChapterDB.subject.ilike(f"%{subject}%"))
            .order_by(ChapterDB.number.asc())
            .limit(12)
            .all()
        )

    chapter_list = [
        {
            "id": ch.id,
            "number": ch.number,
            "name": ch.name,
            "domain": ch.domain,
            "class_level": ch.class_level,
            "subject": ch.subject,
        }
        for ch in chapters
    ]

    # Fetch student-friendly topics (concepts) for this grade & subject
    concept_records = (
        db.query(CurriculumRecordDB)
        .filter(
            CurriculumRecordDB.record_type == "concept",
            CurriculumRecordDB.class_level == grade,
            CurriculumRecordDB.subject.ilike(f"%{subject}%"),
        )
        .limit(60)
        .all()
    )

    topics_list = [
        {
            "id": r.id,
            "name": r.name,
            "chapter_id": r.chapter_id,
            "domain": r.domain,
        }
        for r in concept_records
    ]

    # Always include core Fractions concepts if Grade 6 Math is selected
    if grade == 6 and "math" in subject.lower():
        existing_ids = {t["id"] for t in topics_list}
        for cid, c in CONCEPTS_DB.items():
            if cid not in existing_ids:
                topics_list.insert(
                    0,
                    {
                        "id": c.id,
                        "name": c.name,
                        "chapter_id": "CH07_FRC",
                        "domain": c.domain,
                    },
                )

    return {
        "grade": grade,
        "subject": subject,
        "chapters": chapter_list,
        "topics": topics_list,
    }


@platform_router.get("/diagnostic/generate")
def generate_diagnostic_assessment(
    mode: str = Query("chapter"),
    grade: int = Query(6),
    subject: str = Query("Mathematics"),
    chapter_id: Optional[str] = Query(None),
    concept_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Generates a 20-question diagnostic assessment mapped to CIG concepts & prerequisites
    following the 5/5/4/4/2 category blueprint.
    """
    return generate_diagnostic_questions(
        db=db,
        mode=mode,
        grade=grade,
        subject=subject,
        chapter_id=chapter_id,
        concept_id=concept_id,
    )


def _build_tiered_practice(concept_id: str, concept_name: str) -> List[Dict[str, Any]]:
    """Builds 4 difficulty tiers (Easy, Medium, Hard, Advanced) with step-by-step solutions."""
    base_items = [
        (
            "easy",
            f"Foundational Check ({concept_name})",
            f"Which foundational rule is essential before solving {concept_name} problems?",
            [
                {"id": f"pr_{concept_id}_e_a", "text": "Verify representation and unit consistency first", "is_correct": True},
                {"id": f"pr_{concept_id}_e_b", "text": "Combine numbers directly without checking rules", "is_correct": False},
                {"id": f"pr_{concept_id}_e_c", "text": "Skip prerequisite checks and estimate", "is_correct": False},
                {"id": f"pr_{concept_id}_e_d", "text": "Reverse the given quantities without checking", "is_correct": False},
            ],
            f"pr_{concept_id}_e_a",
            [
                f"Step 1: Recall the definition of {concept_name}.",
                "Step 2: Ensure all representations/units match before operating.",
                "Step 3: Option A correctly captures this foundational rule.",
            ],
        ),
        (
            "medium",
            f"Standard Application ({concept_name})",
            f"When applying {concept_name} to a standard problem, what is the correct intermediate step?",
            [
                {"id": f"pr_{concept_id}_m_a", "text": "Invert the numerator and denominator", "is_correct": False},
                {"id": f"pr_{concept_id}_m_b", "text": "Scale or transform terms proportionally while preserving equivalence", "is_correct": True},
                {"id": f"pr_{concept_id}_m_c", "text": "Drop the smaller term to simplify", "is_correct": False},
                {"id": f"pr_{concept_id}_m_d", "text": "Add numerators and denominators directly", "is_correct": False},
            ],
            f"pr_{concept_id}_m_b",
            [
                "Step 1: Identify what must remain invariant.",
                f"Step 2: Apply proportional/structured transformation for {concept_name}.",
                "Step 3: Option B preserves equivalence.",
            ],
        ),
        (
            "hard",
            f"Multi-Step Reasoning ({concept_name})",
            f"A classmate gets an incorrect answer in {concept_name} after skipping an intermediate check. Which diagnostic check catches the error?",
            [
                {"id": f"pr_{concept_id}_h_a", "text": "Check only the final digit", "is_correct": False},
                {"id": f"pr_{concept_id}_h_b", "text": "Re-verify each prerequisite step and test with a concrete benchmark value", "is_correct": True},
                {"id": f"pr_{concept_id}_h_c", "text": "Repeat the same shortcut twice", "is_correct": False},
                {"id": f"pr_{concept_id}_h_d", "text": "Change the original numbers to match the answer", "is_correct": False},
            ],
            f"pr_{concept_id}_h_b",
            [
                "Step 1: Isolate where the reasoning diverged.",
                "Step 2: Validate against a concrete benchmark case.",
                "Step 3: Option B catches prerequisite and procedural errors.",
            ],
        ),
        (
            "advanced",
            f"Higher-Order Transfer ({concept_name})",
            f"In an unfamiliar real-world scenario requiring {concept_name} and a downstream concept, which strategy is optimal?",
            [
                {"id": f"pr_{concept_id}_a_a", "text": "Decompose into prerequisite sub-problems, solve sequentially, and validate constraints", "is_correct": True},
                {"id": f"pr_{concept_id}_a_b", "text": "Apply a memorized single-step formula blindly", "is_correct": False},
                {"id": f"pr_{concept_id}_a_c", "text": "Ignore boundary conditions", "is_correct": False},
                {"id": f"pr_{concept_id}_a_d", "text": "Combine unrelated terms in a single step", "is_correct": False},
            ],
            f"pr_{concept_id}_a_a",
            [
                "Step 1: Map the scenario to its prerequisite components.",
                "Step 2: Solve each sub-step and verify constraints.",
                "Step 3: Option A demonstrates higher-order transfer.",
            ],
        ),
    ]

    return [
        {
            "id": f"prac_{concept_id}_{diff}",
            "concept_id": concept_id,
            "concept_name": concept_name,
            "difficulty": diff,
            "title": title,
            "prompt": prompt,
            "options": opts,
            "correct_option_id": correct_id,
            "solution_steps": steps,
        }
        for diff, title, prompt, opts, correct_id, steps in base_items
    ]


@platform_router.get("/modules/catalog")
def get_modules_catalog(
    user_id: Optional[str] = Query(None),
    concept_ids: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Returns personalized learning modules mapped to CIG concepts with unique module_id,
    short explanations, video/interactive activity metadata, worked examples,
    4-tier practice questions (Easy/Medium/Hard/Advanced), and completion status.
    """
    requested_cids = [c.strip() for c in concept_ids.split(",") if c.strip()] if concept_ids else []
    if not requested_cids:
        requested_cids = list(LEARNING_MODULES_DB.keys())

    # Load user completions
    completions_map: Dict[str, ModuleCompletionDB] = {}
    if user_id:
        comps = db.query(ModuleCompletionDB).filter_by(user_id=user_id).all()
        for cp in comps:
            completions_map[cp.module_id] = cp

    modules_out: List[Dict[str, Any]] = []
    for idx, cid in enumerate(requested_cids):
        module_id = f"mod_{cid}"
        seed_mod = LEARNING_MODULES_DB.get(cid)
        c_obj = CONCEPTS_DB.get(cid)
        concept_name = (
            seed_mod.concept_name
            if seed_mod
            else (c_obj.name if c_obj else cid.replace("_", " ").replace("-", " ").title())
        )
        comp = completions_map.get(module_id)

        modules_out.append({
            "module_id": module_id,
            "concept_id": cid,
            "concept_name": concept_name,
            "order": idx + 1,
            "is_prerequisite": bool(c_obj and c_obj.downstream_impact),
            "micro_explanation": (
                seed_mod.micro_explanation
                if seed_mod
                else f"Master {concept_name} through concise visual intuition, worked examples, and 4-tier guided practice."
            ),
            "video_activity": {
                "title": f"Interactive Visual Walkthrough: {concept_name}",
                "duration_mins": 4,
                "activity_type": "Interactive Concept Explorer & Worked Simulation",
                "summary": f"Step-by-step visual breakdown of {concept_name} with misconception checkpoints.",
            },
            "worked_examples": (
                [we.model_dump() for we in seed_mod.worked_examples]
                if seed_mod
                else [
                    {
                        "problem": f"Worked Example on {concept_name}",
                        "step_by_step": [
                            "Step 1: Identify the given values and conditions.",
                            f"Step 2: Apply the core principle of {concept_name}.",
                            "Step 3: Check the final result for unit and logic consistency.",
                        ],
                        "solution": "Complete verified solution.",
                    }
                ]
            ),
            "practice_questions": _build_tiered_practice(cid, concept_name),
            "completion_status": comp.status if comp else "pending",
            "progress_percent": comp.progress_percent if comp else 0,
            "completed_at": comp.completed_at.isoformat() if (comp and comp.completed_at) else None,
        })

    return {"modules": modules_out}


@platform_router.post("/modules/complete")
def complete_learning_module(payload: ModuleCompletionRequest, db: Session = Depends(get_db)):
    """Persists module completion and progress status in PostgreSQL."""
    existing = (
        db.query(ModuleCompletionDB)
        .filter_by(user_id=payload.user_id, module_id=payload.module_id)
        .first()
    )
    now = datetime.utcnow()
    if existing:
        existing.status = payload.status
        existing.progress_percent = payload.progress_percent
        existing.updated_at = now
        if payload.status == "completed":
            existing.completed_at = now
    else:
        existing = ModuleCompletionDB(
            module_id=payload.module_id,
            user_id=payload.user_id,
            concept_id=payload.concept_id,
            status=payload.status,
            progress_percent=payload.progress_percent,
            completed_at=now if payload.status == "completed" else None,
        )
        db.add(existing)
    db.commit()
    return {
        "status": "SUCCESS",
        "module_id": payload.module_id,
        "completion_status": existing.status,
        "progress_percent": existing.progress_percent,
    }


@platform_router.post("/practice/attempt")
def record_practice_attempt(payload: PracticeAttemptRequest, db: Session = Depends(get_db)):
    """
    Records a practice question attempt, automatically distinguishing first attempts
    from subsequent attempts in PostgreSQL.
    """
    prior = (
        db.query(PracticeAttemptDB)
        .filter_by(user_id=payload.user_id, question_id=payload.question_id)
        .first()
    )
    is_first = prior is None

    rec = PracticeAttemptDB(
        user_id=payload.user_id,
        module_id=payload.module_id,
        concept_id=payload.concept_id,
        question_id=payload.question_id,
        difficulty=payload.difficulty,
        selected_option_id=payload.selected_option_id,
        is_correct=payload.is_correct,
        is_first_attempt=is_first,
        time_spent_seconds=payload.time_spent_seconds,
    )
    db.add(rec)
    db.commit()

    return {
        "status": "RECORDED",
        "is_first_attempt": is_first,
        "is_correct": payload.is_correct,
        "difficulty": payload.difficulty,
    }


@platform_router.get("/student/dashboard/{user_id}")
def get_student_dashboard(user_id: str, db: Session = Depends(get_db)):
    """
    Unified Student Learning Dashboard aggregating:
    - Overall learning progress & assessment history
    - Concept-wise mastery & identified learning gaps
    - Completed vs pending learning modules
    - Diagnostic vs reassessment comparison
    - First-attempt vs subsequent practice accuracy
    - Next recommended learning activity
    """
    attempts = (
        db.query(AssessmentAttemptDB)
        .filter_by(user_id=user_id)
        .order_by(AssessmentAttemptDB.completed_at.desc())
        .all()
    )
    reports = (
        db.query(DiagnosticReportDB)
        .filter_by(student_id=user_id)
        .order_by(DiagnosticReportDB.created_at.desc())
        .all()
    )
    completions = db.query(ModuleCompletionDB).filter_by(user_id=user_id).all()
    practice_attempts = db.query(PracticeAttemptDB).filter_by(user_id=user_id).all()

    latest_report = reports[0] if reports else None
    diagnoses = latest_report.diagnoses_matrix if (latest_report and latest_report.diagnoses_matrix) else []

    completed_mods = [c.module_id for c in completions if c.status == "completed"]
    pending_mods = [c.module_id for c in completions if c.status != "completed"]

    first_attempts = [p for p in practice_attempts if p.is_first_attempt]
    subsequent_attempts = [p for p in practice_attempts if not p.is_first_attempt]
    first_acc = round(sum(1 for p in first_attempts if p.is_correct) / max(len(first_attempts), 1), 2) if first_attempts else None
    sub_acc = round(sum(1 for p in subsequent_attempts if p.is_correct) / max(len(subsequent_attempts), 1), 2) if subsequent_attempts else None

    # Diagnostic vs Reassessment comparison
    diag_attempts = [a for a in attempts if not a.is_reassessment]
    reass_attempts = [a for a in attempts if a.is_reassessment]

    next_activity = "Start a new Chapter or Concept Diagnostic"
    if latest_report:
        gaps = latest_report.weak_concepts or latest_report.prerequisite_gaps or []
        if gaps and len(completed_mods) < len(gaps):
            next_activity = f"Complete remedial module for '{gaps[0]}'"
        elif not reass_attempts:
            next_activity = "Take Post-Module Reassessment to verify mastery gain"
        else:
            next_activity = "Advance to next curriculum chapter"

    return {
        "user_id": user_id,
        "total_assessments": len(attempts),
        "diagnostic_count": len(diag_attempts),
        "reassessment_count": len(reass_attempts),
        "concept_mastery": diagnoses,
        "weak_concepts": latest_report.weak_concepts if latest_report else [],
        "prerequisite_gaps": latest_report.prerequisite_gaps if latest_report else [],
        "completed_modules": completed_mods,
        "pending_modules": pending_mods,
        "practice_stats": {
            "total_practice_attempts": len(practice_attempts),
            "first_attempt_count": len(first_attempts),
            "first_attempt_accuracy": first_acc,
            "subsequent_attempt_count": len(subsequent_attempts),
            "subsequent_attempt_accuracy": sub_acc,
        },
        "next_recommended_activity": next_activity,
        "assessment_history": [
            {
                "id": a.id,
                "assessment_id": a.assessment_id,
                "mode": a.diagnostic_mode or "chapter",
                "is_reassessment": bool(a.is_reassessment),
                "completed_at": a.completed_at.isoformat() if a.completed_at else None,
                "time_spent_seconds": a.total_time_spent_seconds,
            }
            for a in attempts[:10]
        ],
    }


@platform_router.get("/teacher/analytics")
def get_teacher_learning_analytics(
    subject: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Class-wise Teacher Dashboard & Learning Analytics:
    - Concept-wise learning gaps across the class
    - Students requiring intervention
    - Recurring misconceptions
    - Module effectiveness & weekly progress summary
    """
    reports = db.query(DiagnosticReportDB).order_by(DiagnosticReportDB.created_at.desc()).all()
    if subject and subject.lower() != "all":
        subj_lower = subject.lower()
        filtered_reports = []
        for r in reports:
            combined_text = " ".join([
                r.student_report or "",
                r.teacher_report or "",
                r.admin_summary or "",
                " ".join(r.weak_concepts or []),
            ]).lower()
            if subj_lower in combined_text or (subj_lower == "mathematics" and "fraction" in combined_text):
                filtered_reports.append(r)
        reports = filtered_reports

    completions = db.query(ModuleCompletionDB).all()
    interventions = db.query(TeacherInterventionDB).order_by(TeacherInterventionDB.created_at.desc()).all()

    concept_gap_counts: Dict[str, int] = {}
    misconception_counts: Dict[str, int] = {}
    students_needing_intervention: List[Dict[str, Any]] = []
    seen_students = set()

    for rep in reports:
        for g in (rep.weak_concepts or []):
            concept_gap_counts[g] = concept_gap_counts.get(g, 0) + 1
        for p in (rep.prerequisite_gaps or []):
            concept_gap_counts[p] = concept_gap_counts.get(p, 0) + 1

        ev_sum = rep.evidence_summary or {}
        err_dist = ev_sum.get("error_distribution", {})
        if isinstance(err_dist, dict):
            for k, v in err_dist.items():
                misconception_counts[k] = misconception_counts.get(k, 0) + int(v or 0)

        sid = rep.student_id or rep.student_name
        if sid not in seen_students:
            seen_students.add(sid)
            risk = (rep.risk_prediction or {}).get("overall_risk_level", "LOW")
            if risk in ("HIGH", "CRITICAL", "MODERATE") or (rep.weak_concepts and len(rep.weak_concepts) > 0):
                students_needing_intervention.append({
                    "student_id": rep.student_id,
                    "student_name": rep.student_name or "Student",
                    "report_id": rep.id,
                    "risk_level": risk,
                    "weak_concepts": rep.weak_concepts or [],
                    "prerequisite_gaps": rep.prerequisite_gaps or [],
                    "created_at": rep.created_at.isoformat() if rep.created_at else None,
                })

    completed_count = sum(1 for c in completions if c.status == "completed")
    total_mod_records = len(completions)
    module_completion_rate = round((completed_count / max(total_mod_records, 1)) * 100, 1) if total_mod_records else 0.0

    one_week_ago = datetime.utcnow() - timedelta(days=7)
    weekly_reports = [r for r in reports if r.created_at and r.created_at >= one_week_ago]

    return {
        "total_students_evaluated": len(seen_students),
        "total_reports": len(reports),
        "weekly_evaluations_count": len(weekly_reports),
        "module_completion_rate_percent": module_completion_rate,
        "completed_modules_total": completed_count,
        "class_concept_gaps": sorted(
            [{"concept": k, "student_count": v} for k, v in concept_gap_counts.items()],
            key=lambda x: -x["student_count"],
        ),
        "recurring_misconceptions": sorted(
            [{"misconception": k, "occurrences": v} for k, v in misconception_counts.items()],
            key=lambda x: -x["occurrences"],
        ),
        "students_requiring_intervention": students_needing_intervention[:15],
        "recent_interventions": [
            {
                "id": iv.id,
                "student_id": iv.student_id,
                "student_name": iv.student_name,
                "teacher_name": iv.teacher_name,
                "concept_id": iv.concept_id,
                "observation": iv.observation,
                "action_taken": iv.action_taken,
                "recommended_module_id": iv.recommended_module_id,
                "mastery_before": iv.mastery_before,
                "mastery_after": iv.mastery_after,
                "created_at": iv.created_at.isoformat() if iv.created_at else None,
            }
            for iv in interventions[:20]
        ],
    }


@platform_router.post("/teacher/interventions")
def create_teacher_intervention(payload: TeacherInterventionRequest, db: Session = Depends(get_db)):
    """Logs a teacher intervention, observation, and recommended remedial module."""
    iv = TeacherInterventionDB(
        teacher_id=payload.teacher_id,
        teacher_name=payload.teacher_name,
        student_id=payload.student_id,
        student_name=payload.student_name,
        concept_id=payload.concept_id,
        report_id=payload.report_id,
        recommended_module_id=payload.recommended_module_id,
        observation=payload.observation,
        action_taken=payload.action_taken,
        mastery_before=payload.mastery_before or 0.4,
        mastery_after=payload.mastery_after,
    )
    db.add(iv)
    db.commit()
    db.refresh(iv)
    return {
        "status": "CREATED",
        "intervention_id": iv.id,
        "created_at": iv.created_at.isoformat() if iv.created_at else None,
    }


@platform_router.patch("/teacher/interventions/{intervention_id}/outcome")
def update_intervention_outcome(
    intervention_id: str,
    mastery_after: float = Query(..., ge=0.0, le=1.0),
    action_taken: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Updates post-intervention mastery score to track student improvement."""
    iv = db.query(TeacherInterventionDB).filter_by(id=intervention_id).first()
    if not iv:
        return {"status": "NOT_FOUND"}
    iv.mastery_after = mastery_after
    if action_taken:
        iv.action_taken = action_taken
    db.commit()
    return {
        "status": "UPDATED",
        "intervention_id": iv.id,
        "mastery_before": iv.mastery_before,
        "mastery_after": iv.mastery_after,
    }


@platform_router.get("/teacher/interventions")
def list_teacher_interventions(student_id: Optional[str] = Query(None), db: Session = Depends(get_db)):
    """Lists teacher intervention history, optionally filtered by student_id."""
    q = db.query(TeacherInterventionDB)
    if student_id:
        q = q.filter_by(student_id=student_id)
    rows = q.order_by(TeacherInterventionDB.created_at.desc()).all()
    return [
        {
            "id": iv.id,
            "student_id": iv.student_id,
            "student_name": iv.student_name,
            "teacher_name": iv.teacher_name,
            "concept_id": iv.concept_id,
            "observation": iv.observation,
            "action_taken": iv.action_taken,
            "recommended_module_id": iv.recommended_module_id,
            "mastery_before": iv.mastery_before,
            "mastery_after": iv.mastery_after,
            "created_at": iv.created_at.isoformat() if iv.created_at else None,
        }
        for iv in rows
    ]
